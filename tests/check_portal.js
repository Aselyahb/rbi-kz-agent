// Smoke test the self-contained dashboard without network or browser dependencies.
const fs = require('node:fs');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const html = fs.readFileSync('dashboard/build/index.html','utf8');
const script = html.split('<script>')[1].split('</script>')[0];
const app = {querySelectorAll:()=>[]};
const archive = {value:0}, report={};
const doc = {querySelector(s){
  if(s==='#app')return app;
  if(s==='#archive')return app.innerHTML?.includes('id="archive"') ? archive : null;
  if(s==='.report')return report;
  return {};
}};
const env = vm.createContext({document:doc,window:{scrollTo(){}},location:{search:'',hash:''}});
vm.runInContext(script,env,{timeout:3000});
const pages=vm.runInContext('pages.map(x=>x[0])',env);
assert.equal(pages.length,13);
for(const page of pages){
  env.location.hash='#'+page;
  vm.runInContext('render()',env,{timeout:3000});
  assert.match(app.innerHTML,/<main>/);
  assert.doesNotMatch(app.innerHTML,/undefined|\[object Object\]/);
}
if(vm.runInContext('DATA.reports.length',env)){
  for(let i=0;i<vm.runInContext('DATA.reports.length',env);i++){
    archive.value=i;
    archive.onchange();
    assert.match(report.innerHTML,/<table>/);
    assert.match(report.innerHTML,/id="part-11"/);
    assert.doesNotMatch(report.innerHTML,/config\/region|collect_since|weekly|run_id|\|---|<script/i);
  }
}
console.log('Portal views:', pages.length);

for(let i=0;i<7;i++){
  env.location.hash='#banks';
  vm.runInContext('bankTab='+i+';render()',env,{timeout:3000});
  assert.match(app.innerHTML,/id="marketResults"/);
  if(i===1)assert.match(app.innerHTML,/id="product"/);
}

env.location.hash='#overview';
vm.runInContext('render()',env);
for(const title of ['Главные выводы','Ключевые показатели','Изменения конкурентов',
    'Риски для внимания','Топ возможностей']){
  assert.ok(app.innerHTML.includes(title),title);
}
assert.ok(app.innerHTML.indexOf('href="#employers"')<app.innerHTML.indexOf('href="#sector"'));

const dashboard=vm.runInContext('DATA', env);
assert.equal(Object.values(dashboard.verification).reduce((sum,n)=>sum+n,0),dashboard.reviews.length);
assert.equal(dashboard.verification.archived,dashboard.indicators.filter(i=>i.archived_since).length);
env.location.hash='#metrics';
vm.runInContext('render()',env);
if(dashboard.indicators.some(i=>i.name.startsWith('ВВП, индекс')&&i.value===104.7&&i.prev_value===104.2&&!i.archived_since)){
  assert.match(app.innerHTML,/4,2% → 4,7% · [+]0,5 п.п./);
}
if(dashboard.verification.archived)assert.match(app.innerHTML,/Архив · обновление не получено/);
env.location.hash='#trend';
vm.runInContext('render()',env);
if(dashboard.indicators.some(i=>i.change_pp!=null&&!i.archived_since))assert.match(app.innerHTML,/процентных пунктах/);

for(const item of dashboard.indicators.filter(i=>i.archived_since)){
  assert.ok(!app.innerHTML.includes('<span>'+item.name+'<br>'),item.name);
}
const raw=JSON.parse(fs.readFileSync('data/latest.json','utf8'));
assert.deepStrictEqual(JSON.parse(JSON.stringify(dashboard.verification)),raw.verification);

env.location.hash='#overview';
vm.runInContext('render()',env);
const lead=app.innerHTML.match(/<section class="card executive-lead">([\s\S]*?)<\/section>/)[1];
assert.doesNotMatch(lead,/\]\(https:/);
const sample=vm.runInContext("inline('Условия ([ссылка](https://halykbank.kz/credit/bez-zaloga)). <script>',true)",env);
assert.match(sample, /href="https:\/\/halykbank.kz\/credit\/bez-zaloga"[^>]*>halykbank.kz ↗<\/a>/);
assert.doesNotMatch(sample,/<script>/);
assert.ok(lead.includes('Главные выводы'));
const renderPlan=vm.runInContext('companyDialogContent',env);
const company={name:'Test',bin:'123'};
assert.match(renderPlan(company,'advice'),/Шаблон/);
const partial=renderPlan(company,'advice',{opening:'Тест'});
assert.match(partial,/Частичный анализ/);
assert.doesNotMatch(partial,/У нас уже есть банк/);
const personalized=renderPlan(company,'advice',{complete:true,focus:'Акцент',director_script:'Директор',accountant_script:'Бухгалтер',benefit:'Эффект',closing:'Завершение',objections:[{objection:'Цена',response:'Ответ'}],facts:[{fact:'Событие',use:'Повод',url:'https://example.org/'}]});
for(const key of ['Акцент','Директор','Бухгалтер','Эффект','Завершение','Цена','Ответ','Событие','Повод'])assert.ok(personalized.includes(key));
assert.doesNotMatch(personalized,/Шаблон|У нас уже есть банк/);
