import {normalize,measurements,resultPanel,structureRecord} from './details.js';
import {button,el,section,fields,source,json,flex,get} from './api.js';
import {num,unit,prop} from './formatters.js';
import {grid,raw,routeList,browse,profileView} from './cards.js';

const salt=r=>r.salt==null?'—':num(r.salt/1000);
const value=r=>r.label||num(r.value)+' '+unit(r.unit);
const point=r=>[num(r.temp)+' °C',salt(r)+' г/л',num(r.conc)+' '+(r.condition.surfactant_concentration_unit||'')].join(' · ');
function records(rows){
  const groups=rows.map(r=>({id:r.id,name:r.reported||r.id,rows:[r]}));
  return grid(['ПАВ','Свойство','Значение','°C','г/л','Концентрация','Источник'],rows.map((r,i)=>{
    const g=groups[i];
    return [button(g.name,()=>browse(groups,i,x=>profileView(x)),'text'),prop(r.code),value(r),num(r.temp),salt(r),num(r.conc)+' '+(r.condition.surfactant_concentration_unit||''),r.sources.map(s=>s.identifier||s.uid).join(', ')];
  }),i=>browse(groups,i,g=>resultPanel(g,measurements(g,g.rows.map(r=>normalize(r,g))))));
}

function curve(g){
  const box=el('div'),title=el('p','Концентрация, мас.% → МФН, мН/м','note');
  const points=g.curve, max=Math.max(...points.map(p=>p[1]),1e-12);
  for(const [x,y] of points){
    const bar=button(num(x)+' %',()=>{title.textContent=num(x)+' мас.% → '+num(y)+' мН/м';},'text');
    const b=el('div',null,'bar');
    b.style.width=Math.max(1,y/max*100)+'%';
    if(g.effective.includes(x))b.style.background='#138073';
    const track=el('div',null,'track');track.append(b);
    box.append(flex(bar,track,el('span',num(y))));
  }
  box.prepend(title);
  box.append(el('strong',g.effective.length?'Подходящие точки, мас.% — '+g.effective.map(num).join(' · '):'Нет точек в заданном диапазоне'));
  return box;
}
function heatmap(rows){
  rows=rows.filter(r=>r.temp!=null&&r.salt!=null&&r.value!=null&&r.code==='oil_water_ift');
  const axis=k=>[...new Set(rows.map(r=>r[k]))].sort((a,b)=>a-b);
  const cols=axis('salt'),temps=axis('temp'),detail=el('div'),box=el('div');
  if(!rows.length)return el('p','Нет точек с температурой и минерализацией.');
  const unique=[...new Set(rows.map(r=>r.value))].sort((a,b)=>a-b);
  box.append(el('p','МФН, мН/м · Темнее при меньшем значении. Нажмите ячейку для просмотра измерений.','note'),
    grid(['°C / г/л',...cols.map(x=>num(x/1000))],temps.map(t=>[num(t),...cols.map(s=>{
      const subset=rows.filter(r=>r.temp===t&&r.salt===s);
      if(!subset.length)return '—';
      const v=Math.min(...subset.map(r=>r.value));
      const cell=button(num(v),()=>detail.replaceChildren(records(subset)));
      cell.style.background='hsl(170 54% '+(67+27*unique.indexOf(v)/unique.length)+'%)';
      return cell;
    })])),detail);
  return box;
}
function card(g,data){
  const box=el('div'),p=data.plan;

  if(g.family)box.append(el('p',g.family,'note'));
  if(g.origin)box.append(el('span',g.origin,'badge'));
  if(g.prediction){
    const v=g.prediction;
    box.append(el('p','Оценка · '+num(+v.value.toPrecision(4))+' мН/м','value'),
      fields({'Метод':v.method,'Концентрация, мас.%':v.x,'Температура, °C':p.temp?.ge,'Минерализация, г/л':p.salt?.ge/1000,
        'Записей':v.n,'Структур в проверке':v.test_structures,'Проверочных точек':v.test_rows,
        'MAE log₁₀ на проверке':v.mae_log10?.toFixed(3),'Ошибка медианы':v.baseline_mae_log10?.toFixed(3),
        'Ошибка интерполяции log₁₀':v.interpolation_mae_log10?.toFixed(3),'Опорные данные':v.support.join(', ')}));
  }
  if(g.rows.length>1)for(const a of g.stats)box.append(el('strong',prop(a.code)+' · '+unit(a.unit)),
    el('p','Мин. '+num(a.min)+'   ·   Медиана '+num(a.median)+'   ·   Макс. '+num(a.max)+'   ·   Измерений '+a.n,'note'));

  if(g.curve)box.append(el('p',point(g.rows[0]).split(' · ').slice(0,2).join(' · '),'note'),curve(g));
  if(p.mode==='map')box.append(heatmap(g.rows));
  if(p.structures){
    for(const c of g.components.filter(c=>c.smiles)){
      const image=el('img');image.src='/compounds/'+encodeURIComponent(c.id)+'/structure.png';
      image.alt=c.name||'Структура компонента';image.loading='lazy';box.append(image);
    }
    if(!g.components.some(c=>c.smiles))box.append(el('p','Структура отсутствует','note'));
  }
  if(g.rows.length)box.append(el('h3','Измерения и источники'),measurements(g,g.rows.map(r=>normalize(r,g))));
  return box;
}

function csv(data){
  const matrix=[['ПАВ','Код','Значение','Условия','Источники','Маршруты','Прогноз МФН мН/м','Сходство (0–1)','Ароматических колец','Длина цепи','Ветвление','Основание','Гидрофоб каталога']];
  for(const g of data.items)for(const r of g.rows.length?g.rows:[null])matrix.push([g.name,r?.code,r&&value(r),r&&point(r),
    r?.sources.map(s=>s.identifier||s.uid).join(' | '),g.routes.join(' | '),g.prediction?.value,g.chemistry?.similarity,g.chemistry?.features?.rings,g.chemistry?.features?.chain,g.chemistry?.features?.branched,g.chemistry?.origin,g.chemistry?.description]);
  for(const g of data.predictions||[])for(const v of g.points)matrix.push([g.name,'Прогноз kNN','',num(v.temp)+' °C · '+salt(v)+' г/л · '+num(v.x)+'%',v.reference,'',v.value]);
  const quote=x=>'"'+String(x??'').replace(/^\s*[=+@-]/,v=>"'"+v).replaceAll('"','""')+'"';
  const a=el('a');a.download='study.csv';a.href=URL.createObjectURL(new Blob(['\ufeff'+matrix.map(row=>row.map(quote).join(';')).join('\r\n')]));
  a.click();setTimeout(()=>URL.revokeObjectURL(a.href),5000);
}

export function research(data,result){
  const p=data.plan;
  if(data.notes.length)result.append(section('Справочные данные без подтверждения условий',()=>records(data.notes)));
  if(!data.items.length)return;
  const paths=g=>g.routes.map(i=>data.routes[i]);
  const make=g=>profileView(g,null,g.catalog?'Каталог':'Состав и структура',g.catalog?paths(g):null);
  function makeResult(g){
    if(g.rows.length||g.prediction)return resultPanel(g,card(g,data));
    const content=el('div');
    if(p.routes&&g.routes.length)content.append(routeList(paths(g)));
    if(g.chemistry)content.append(structureRecord(g));
    if(!content.childElementCount)content.append(el('p','Маршруты для этой записи отсутствуют.'),raw(g));
    return resultPanel(g,content,g.catalog?()=>browse([g],0,make):null);
  }
  const panel=el('div'),filters=flex(),tools=flex(),selected=new Set();
  let offset=0,onlyRoutes=false,onlySelected=false,origin='',sort='';
  const origins=[...new Set(data.items.map(g=>g.origin).filter(Boolean))];
  for(const key of origins)filters.append(button(key+' · '+data.items.filter(g=>g.origin===key).length,()=>{origin=key;offset=0;draw();}));
  if(data.predictions?.length){
    result.append(section('Исследовательские прогнозы kNN · '+data.predictions.length+' образцов',()=>{
      const box=el('div');
      const points=data.predictions.flatMap(g=>g.points.map(v=>({g,v})));
      const predictionRecord=({g,v})=>{
        const node=fields({'Температура, °C':num(v.temp),'Минерализация, г/л':salt(v),'Концентрация, мас.%':num(v.x),'Прогноз МФН, мН/м':num(v.value),'Погрешность MAE log₁₀':num(v.mae_log10)});
        const body=el('div');body.append(node,raw(v));return resultPanel(g,body);
      };
      box.append(el('p','Прогнозы рассчитаны заново в условиях найденных измерений. Структура прогнозируемого вещества исключена из обучения. Проверочная MAE log₁₀ — '+num(+data.predictions[0].points[0].mae_log10.toFixed(3)),'note'),
        grid(['ПАВ','°C','г/л','мас.%','Оценка, мН/м','Проверка'],points.map(({g,v})=>[button(g.name,()=>browse([g],0,make),'text'),num(v.temp),salt(v),num(v.x),num(+v.value.toPrecision(4)),raw(v)]),i=>browse(points,i,predictionRecord)));
      return box;
    }));
  }
  const sortBox=el('select');
  for(const [key,label] of [['','По запросу'],['min','По минимуму'],['median','По медиане'],['count','Больше измерений'],['routes','Больше маршрутов']])if(p.codes?.length||!key||key==='routes')sortBox.append(new Option(label,key));
  sortBox.onchange=()=>{sort=sortBox.value;offset=0;draw();};
  const routes=button('С синтезом · '+data.summary.with_routes,()=>{onlyRoutes=!onlyRoutes;offset=0;draw();});
  const compare=button('Сравнить выбранные',()=>{onlySelected=true;offset=0;draw();});
  tools.append(sortBox,routes,compare,button('Сбросить',()=>{onlySelected=onlyRoutes=false;origin=sort=sortBox.value='';offset=0;draw();}));
  result.append(flex(button('Excel · вся выдача',()=>{location.href='/research/'+data.context+'/xlsx';}),
    button('CSV',()=>csv(data))));
  result.append(filters,tools,panel);
  function draw(){
    const rows=data.items.filter(g=>(!onlyRoutes||g.routes.length)&&(!onlySelected||selected.has(g))&&(!origin||g.origin===origin));
    if(sort)rows.sort((a,b)=>sort==='count'?b.rows.length-a.rows.length:sort==='routes'?b.routes.length-a.routes.length:
      (a.stats[0]?.unit||'').localeCompare(b.stats[0]?.unit||'')||(a.stats[0]?.[sort]??Infinity)-(b.stats[0]?.[sort]??Infinity));
    const page=rows.slice(offset,offset+10),detail=el('div');
    routes.className=onlyRoutes?'primary':'light';
    const update=()=>{compare.textContent='Сравнить · '+selected.size;compare.disabled=selected.size<2;};
    update();
    panel.replaceChildren(el('p',(origin||'Результаты')+' · '+rows.length,'note'));
    const pick=g=>{
      const cb=Object.assign(el('input'),{type:'checkbox',checked:selected.has(g)});
      cb.onchange=()=>{if(cb.checked)selected.add(g);else selected.delete(g);update();};
      const label=el('label');label.append(cb,' Сравнить');return label;
    };
    const synth=!p.codes?.length;
    const categorical=p.codes?.includes('water_compatibility_state');
    const prediction=p.mode==='prediction';
    const compact=(g,fmt)=>{
      const vals=[...new Set(g.rows.map(fmt))];
      return vals.slice(0,4).join(' · ')+(vals.length>4?' …':'')||'—';
    };
    const headers=p.mode==='chemical'?['ПАВ','Аром. колец','Цепь','Ветвление','Основание','Синтез','Выбор']:prediction?['ПАВ','Метод','Оценка МФН, мН/м','Концентрация, %','Выбор']:
      categorical?['ПАВ','Наблюдения','°C','г/л','Записей','Выбор']:synth?['ПАВ','Маршрутов','С описанием','Источников','Выбор']:
      ['ПАВ','Показатель','Минимум','Медиана','°C','г/л','Конц.','Точек','Синтез','Выбор'];
    panel.append(grid(headers,page.map((g,i)=>{
      const name=button(g.name||g.id,()=>browse(rows,offset+i,make),'text');
      const c=g.chemistry,f=c?.features;
      const label=el('span');label.append(name);
      if(c?.similarity!=null)label.append(' · '+num(+(100*c.similarity).toFixed(1))+'%');
      if(p.mode==='chemical')return [label,f?.rings??'—',f?.chain?'C'+f.chain:'—',f?f.branched?'Да':'Нет':'—',[c.origin,c.description].filter(Boolean).join(' · '),g.routes.length,pick(g)];
      if(prediction)return [label,g.prediction.method,num(g.prediction.value),num(g.prediction.x),pick(g)];
      if(categorical)return [label,compact(g,value),compact(g,r=>num(r.temp)),compact(g,salt),g.rows.length,pick(g)];
      if(synth){
        const paths=g.routes.map(id=>data.routes[id].raw);
        return [label,paths.length,paths.filter(r=>r.procedure).length,new Set(paths.map(r=>r.source_identifier).filter(Boolean)).size,pick(g)];
      }
      const a=g.stats[0];
      return [label,a?g.stats.map(v=>prop(v.code)+' '+unit(v.unit)).join(' / '):compact(g,value),g.stats.map(v=>num(v.min)).join(' / ')||'—',g.stats.map(v=>num(v.median)).join(' / ')||'—',
        compact(g,r=>num(r.temp)),compact(g,salt),compact(g,r=>num(r.conc)+' '+(r.condition.surfactant_concentration_unit||'')),
        g.rows.length,g.routes.length||'—',pick(g)];
    }),i=>browse(rows,offset+i,makeResult)));
    const pager=flex();
    if(offset)pager.append(button('← Назад',()=>{offset-=10;draw();}));
    pager.append(el('span',rows.length?(offset+1)+'–'+(offset+page.length)+' из '+rows.length:'Нет совпадений','note'));
    if(offset+10<rows.length)pager.append(button('Следующие 10 →',()=>{offset+=10;draw();}));
    panel.append(pager);
  }
  draw();
}
