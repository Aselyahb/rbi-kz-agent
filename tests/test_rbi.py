"""Проверки хранилища и сборки дашборда 3.0. Запуск: python3 -m unittest discover -s tests
Все проверки идут на временной копии репозитория с --no-git: история, журнал и данные репозитория не меняются."""
import json, os, re, shutil, subprocess, sys, tempfile, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import rbi  # noqa: E402


class Pure(unittest.TestCase):
    def test_kinds(self):
        k = rbi.indicator_kind
        self.assertEqual(k({"name": "ВВП, индекс физического объёма", "unit": "%"}), "index")
        self.assertEqual(k({"name": "Индекс реальной заработной платы", "unit": "%"}), "index")
        self.assertEqual(k({"name": "Рост объёма строительных работ", "unit": "% г/г"}), "growth")
        self.assertEqual(k({"name": "Уровень безработицы", "unit": "%"}), "rate")
        self.assertEqual(k({"name": "Базовая ставка НБРК", "unit": "% годовых"}), "rate")
        self.assertEqual(k({"name": "Кредиты экономике", "unit": "трлн тенге"}), "level")
        self.assertEqual(k({"name": "x", "unit": "%", "kind": "level"}), "level")

    def test_periods(self):
        p = rbi.period_info
        self.assertEqual(p("январь–сентябрь 2026"), ("2026-09-30", "cum9"))
        self.assertEqual(p("III квартал 2026"), ("2026-09-30", "quarter"))
        self.assertEqual(p("ноябрь 2026"), ("2026-11-30", "month"))
        self.assertEqual(p("на 2026-11-01"), ("2026-11-01", "date"))
        self.assertEqual(p("февраль 2028"), ("2028-02-29", "month"))

    def test_regions(self):
        ref = rbi.regions_ref()
        self.assertEqual(len(ref), 20)
        self.assertEqual(sum(r["kind"] == "city" for r in ref), 3)
        self.assertEqual(rbi.match_region("РК"), "")
        self.assertEqual(rbi.match_region("г. Алматы"), "almaty")
        self.assertEqual(rbi.match_region("Алматинская область"), "almaty-obl")
        self.assertEqual(rbi.match_region("ВКО"), "vko")

    def test_evidence(self):
        e = rbi.event_evidence
        self.assertEqual(e("Базовая ставка сохранена", "https://nationalbank.kz/ru/news/1"), "official")
        self.assertEqual(e("Новость", "https://kursiv.media/x"), "media")
        self.assertEqual(e("ВВП вырос (в пересказе СМИ)", "https://ru.themoscowtimes.com/x"), "unverified")

    def test_geo(self):
        g = json.load(open(rbi.GEO, encoding="utf-8"))
        self.assertEqual(len(g["features"]), 20)
        ids = {f["properties"]["id"] for f in g["features"]}
        self.assertEqual(ids, {r["id"] for r in rbi.regions_ref()})

    def test_snapshot_rules(self):
        s = {k: [] for k in ("indicators", "warnings", "opportunities", "competitors", "actions", "gaps")}
        s["events"] = [{"title": "t", "url": "https://kursiv.media/a", "evidence": "official"}]
        self.assertTrue(any("official" in p for p in rbi.validate_snapshot(s)))
        s["events"] = []
        s["regions"] = [{"id": "nowhere"}]
        self.assertTrue(any("не найден" in p for p in rbi.validate_snapshot(s)))


class Pipeline(unittest.TestCase):
    """Полный цикл start -> commit для weekly и monitoring на копии репозитория."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.repo = os.path.join(self.tmp, "repo")
        shutil.copytree(ROOT, self.repo, ignore=shutil.ignore_patterns(".git", "__pycache__", "node_modules"))
        lock = os.path.join(self.repo, "data", "state", "lock.json")
        if os.path.exists(lock):
            os.remove(lock)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def run_cmd(self, *args):
        r = subprocess.run([sys.executable, os.path.join(self.repo, "scripts", "rbi.py"), "--no-git", *args],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        return r.stdout

    def hist_bytes(self):
        d = os.path.join(self.repo, "data", "history")
        return {f: open(os.path.join(d, f), "rb").read() for f in os.listdir(d)}

    def page_data(self):
        html = open(os.path.join(self.repo, "dashboard", "build", "index.html"), encoding="utf-8").read()
        m = re.search(r"/\*DATA-START\*/\nconst DATA = (.*);\n/\*DATA-END\*/", html, re.S)
        g = re.search(r"/\*GEO-START\*/\nconst GEO = (.*);\n/\*GEO-END\*/", html, re.S)
        return html, json.loads(m.group(1)), json.loads(g.group(1))

    def cycle(self, task, snap, rows):
        before = self.hist_bytes()
        out = json.loads(self.run_cmd("start", "--task", task))
        inbox = os.path.join(self.repo, out["inbox"])
        json.dump(rows, open(os.path.join(inbox, "rows.json"), "w"), ensure_ascii=False)
        json.dump(snap, open(os.path.join(inbox, "snapshot.json"), "w"), ensure_ascii=False)
        open(os.path.join(inbox, "report.md"), "w").write("тест")
        res = json.loads(self.run_cmd("commit", "--run", out["run_id"]))
        after = self.hist_bytes()
        for f, b in before.items():
            self.assertTrue(after[f].startswith(b), f"старые строки изменены в {f}")
        return res

    def test_monitoring_no_news_keeps_design(self):
        latest = json.load(open(os.path.join(self.repo, "data", "latest.json"), encoding="utf-8"))
        snap = {k: v for k, v in latest.items() if k not in ("changes", "updated", "run_id", "status")}
        res = self.cycle("monitoring", snap, {n: [] for n in rbi.TABLES})
        self.assertEqual(sum(res["added"].values()), 0)
        html, data, geo = self.page_data()
        self.assertIn('id="nav"', html)
        self.assertEqual(data["schema"], "3.0")
        self.assertEqual(len(geo["features"]), 20)
        self.assertEqual(len(data["regions_ref"]), 20)
        self.assertGreater(len(data["history"]["pokazateli"]), 0)
        gdp = [e for e in data["events"] if "4,7%" in e["title"]]
        self.assertTrue(gdp and all(e["evidence"] == "unverified" for e in gdp))

    def test_weekly_duplicates_and_rate_change(self):
        latest = json.load(open(os.path.join(self.repo, "data", "latest.json"), encoding="utf-8"))
        snap = {k: v for k, v in latest.items() if k not in ("changes", "updated", "run_id", "status")}
        snap = json.loads(json.dumps(snap))
        for i in snap["indicators"]:
            if i["name"] == "Годовая инфляция (ИПЦ)":  # тестовый новый период, только во временной копии
                i.update({"value": 9.0, "period": "декабрь 2026", "prev_value": None, "prev_period": ""})
        _, hist = rbi.read_table("pokazateli")
        dup = dict(hist[0]); dup.pop("run_id"); dup["verified"] = True
        res = self.cycle("weekly", snap, {"pokazateli": [dup]})
        self.assertEqual(res["duplicates_skipped"], 1)
        new = json.load(open(os.path.join(self.repo, "data", "latest.json"), encoding="utf-8"))
        inf = [i for i in new["indicators"] if i["name"] == "Годовая инфляция (ИПЦ)"][0]
        self.assertEqual(inf["prev_value"], 9.2)
        self.assertIsNone(inf["change_pct"])  # ставка: изменение в п.п., а не в %
        self.assertTrue(any("−0,20 п.п." in c or "-0,20 п.п." in c for c in new["changes"]), new["changes"])
        _, data, _ = self.page_data()
        self.assertIsNotNone(data["previous"])


if __name__ == "__main__":
    unittest.main()
