// Браузерная проверка собранного дашборда: node tests/ui_test.js [путь к index.html]
// Нужен Playwright (require('playwright')). Шрифты Google в тесте отключены: страница должна работать и без них.
const {chromium}=require('playwright');const path=require('path');
const file='file://'+path.resolve(process.argv[2]||path.join(__dirname,'..','dashboard','build','index.html'));
const fails=[];const ok=(c,m)=>{if(!c)fails.push(m)};
(async()=>{const b=await chromium.launch();
 for(const [w,h,tag] of [[1440,900,'desktop'],[820,1180,'tablet'],[390,844,'phone']]){
  const p=await b.newPage({viewport:{width:w,height:h}});const errs=[];
  p.on('pageerror',e=>errs.push(e.message));await p.route(/fonts\.(googleapis|gstatic)/,r=>r.abort());
  await p.goto(file);
  for(const pg of ['home','regions','economy','banking','risks','opportunities','competitors','events','actions','history','sources']){
   await p.evaluate(x=>location.hash=x,pg);await p.waitForTimeout(120);
   const t=await p.textContent('#view');ok(t.length>200,`${tag}/${pg}: раздел пуст`);ok(!/Раздел не удалось отобразить|undefined|NaN/.test(t),`${tag}/${pg}: ошибка, undefined или NaN в тексте`);
   ok(!(await p.evaluate(()=>document.documentElement.scrollWidth>innerWidth+1)),`${tag}/${pg}: горизонтальная прокрутка`);
  }
  ok(!errs.length,`${tag}: ошибки JS: ${errs.join('; ')}`);
  if(tag==='phone'){await p.click('#menuBtn');ok(await p.evaluate(()=>document.querySelector('#side').classList.contains('open')),'phone: меню не открывается');
   await p.click('#nav a[data-page=risks]');await p.waitForTimeout(250);ok((await p.textContent('#title'))==='Риски и предупреждения','phone: переход из меню');}
  await p.close()}
 const p=await b.newPage({viewport:{width:1440,height:900}});await p.route(/fonts\.(googleapis|gstatic)/,r=>r.abort());await p.goto(file+'#economy');await p.waitForTimeout(150);
 const cards=await p.$$eval('.kpi',a=>a.map(x=>x.innerText));const find=re=>cards.find(c=>re.test(c))||'';
 ok(/Рост на 4,2%/.test(find(/ВВП/)),'ВВП 104,2 → «Рост на 4,2%»');
 ok(/Снижение на 1,6%/.test(find(/реальной заработной/)),'реальная зарплата 98,4 → «Снижение на 1,6%»');
 ok(/−0,1 п\.п\./.test(find(/безработицы/)),'безработица: изменение в п.п.');
 ok(/−2,25 п\.п\./.test(find(/Базовая ставка/)),'базовая ставка: −2,25 п.п.');
 await p.evaluate(()=>location.hash='banking');await p.waitForTimeout(100);const bc=await p.$$eval('.kpi',a=>a.map(x=>x.innerText));ok(/\+12,0% за год/.test(bc.find(c=>/экономике/.test(c))||''),'кредиты: +12,0% за год');
 await p.evaluate(()=>location.hash='economy');await p.waitForTimeout(100);await p.click('[data-econ="Цены и ставки"]');ok((await p.$$('.kpi')).length===2,'фильтр групп показателей');
 await p.click('.kpi');ok(await p.isVisible('#drawer.on'),'панель подробностей открывается');ok(/Почему это важно для банка/.test(await p.textContent('#drPanel')),'панель: 5 вопросов');await p.keyboard.press('Escape');
 await p.evaluate(()=>location.hash='risks');await p.waitForTimeout(100);await p.click('[data-risk=method]');ok((await p.$$('.risk')).length===1,'фильтр «изменение учёта»');ok(/не означает массового закрытия/.test(await p.textContent('#view')),'МСП: методологическое пояснение');
 await p.evaluate(()=>location.hash='opportunities');await p.waitForTimeout(100);await p.click('[data-opp=project]');ok(/проектов пока нет/.test(await p.textContent('#view')),'возможности: фильтр проектов');
 await p.evaluate(()=>location.hash='competitors');await p.waitForTimeout(100);await p.click('[data-bank="Halyk Bank"]');ok((await p.$$('#view article')).length===1,'конкуренты: фильтр банка');ok(/лучший продукт не определяется|сравнивать не с чем/.test(await p.textContent('#view')),'конкуренты: нет «лучшего» при несопоставимости');
 await p.evaluate(()=>location.hash='events');await p.waitForTimeout(100);await p.click('[data-eve=unverified]');const ev=await p.textContent('#view');ok(/4,7%/.test(ev)&&/НЕ ПОДТВЕРЖДЕНО/.test(ev),'ВВП 4,7% помечен как неподтверждённый');
 await p.click('[data-eve=official]');ok(!/4,7%/.test(await p.textContent('.tl')),'ВВП 4,7% не среди официальных фактов');
 await p.fill('#evq','ставк');await p.waitForTimeout(100);ok((await p.$$('.ev')).length>=1,'поиск событий');
 await p.evaluate(()=>location.hash='actions');await p.waitForTimeout(100);await p.click('[data-pri="0"]');const hi=(await p.$$('.act')).length;ok(hi>0&&hi<8,'план: фильтр приоритета');
 await p.evaluate(()=>location.hash='regions');await p.waitForTimeout(150);ok((await p.$$('.map path[data-reg]')).length===17&&(await p.$$('.map circle[data-reg]')).length===3,'карта: 17 областей и 3 города');
 await p.click('.map path[data-reg=karaganda]');await p.waitForTimeout(100);ok(/Данные по региону ещё не собраны/.test(await p.textContent('#view')),'регион без данных: уведомление');
 await p.selectOption('#regsel','almaty');await p.waitForTimeout(100);ok(/Алматы/.test(await p.textContent('.mapwrap > .card:last-child h2')),'выбор региона в списке');
 await p.evaluate(()=>location.hash='history');await p.waitForTimeout(150);await p.selectOption('#hs',{index:0});ok(await p.$('#hchart circle'),'график истории (≥2 наблюдения)');
 const opts=await p.$$eval('#hs option',o=>o.map(x=>x.value));const one=opts.find(v=>/Базовая ставка/.test(v));if(one){await p.selectOption('#hs',one);await p.waitForTimeout(100);ok(/Недостаточно наблюдений/.test(await p.textContent('#view')),'история: уведомление при 1 наблюдении')}
 await b.close();
 console.log(fails.length?'НЕ ПРОЙДЕНО:\n- '+fails.join('\n- '):'Все проверки интерфейса пройдены');process.exit(fails.length?1:0)})();
