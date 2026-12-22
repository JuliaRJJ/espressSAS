import {button,el,section,fields,source,json,flex,link} from './api.js';
import {medium,title,unit,num,flag,prop} from './formatters.js';
import {stats} from './charts.js';
import {downloads} from './export.js';

function record(r){
  const box=el('div');
  box.append(el('strong',title(r)),fields({[prop(r.property_code)]:num(r.value)+' '+unit(r.unit),
    'Расчётное значение':flag(r.is_calculated),'Тип записи':r.record_kind==='measurement'?'Измерение':r.record_kind,
    'ID измерения':r.measurement_uid,'ID образца':r.sample?.uid}));
  if(!r.conditions.length)box.append(el('p','Условия не указаны.'));
  for(const c of r.conditions)box.append(fields({'Температура, °C':num(c.temperature_c),'Среда':medium(c.medium),
    'Добавки':c.additives_raw,'Солёность, мг/л':num(c.salinity_mg_l),'pH':num(c.ph),'ID условий':c.uid}));
  const refs=el('div');
  for(const s of r.sources)refs.append(flex(source(s),el('span',s.title||s.uid,'note')));
  if(!r.sources.length)refs.append(el('p','Источник не указан'));
  refs.append(fields({'Обозначение в источнике':r.source_locator,'Исходные значения':r.reported_values.map(v=>
    [v.raw_value,v.raw_unit].filter(Boolean).join(' ')).join(' · ')}));
  for(const c of r.catalog_evidence)refs.append(fields({'Каталог ПАВ96':link(c.name||c.uid,c.source_url),
    'Тип совпадения':c.match_type,'Связь с источником':c.reference_match_type,'Запись':c.source_locator}));
  box.append(section('Источники и данные измерения',refs,true),section('Исходная запись JSON',json(r)));
  return box;
}

export function table(rows){
  const container=el('div');
  const controls=flex(),display=el('div');
  const select=el('select');
  select.setAttribute('aria-label','Среда');
  select.append(new Option('Все среды',''));
  const all=rows.flatMap(r=>r.conditions);
  for(const m of new Set(all.map(c=>c.medium).filter(Boolean)))select.append(new Option(medium(m),m));
  const bound=placeholder=>Object.assign(el('input'),{type:'number',step:'any',placeholder,title:placeholder});
  const low=bound('От °C'), high=bound('До °C');
  const calc=el('select');
  calc.setAttribute('aria-label','Тип значения');
  for(const [text,key] of [['Все значения',''],['Расчётные','true'],['Без расчёта','false'],['Не указано','null']])calc.append(new Option(text,key));
  controls.append(select,low,high,calc);
  const join=(r,k,fmt)=>r.conditions.map(c=>fmt(c[k])).join(' / ')||'—';
  const columns=[
    ['Значение',r=>num(r.value)+' '+unit(r.unit),r=>r.value],
    ['°C',r=>join(r,'temperature_c',num),r=>r.conditions[0]?.temperature_c],
    ['Среда',r=>join(r,'medium',medium)],
    ['Добавки',r=>join(r,'additives_raw',v=>v||'—')],
    ['Источник',r=>r.sources.map(s=>s.identifier||s.title||s.uid).join(', ')||'—']
  ];
  let sort=-1, direction=1;
  function show(){
    const visible=rows.filter(r=>(!calc.value||String(r.is_calculated)===calc.value)&&
      ((!select.value&&!low.value&&!high.value)||r.conditions.some(c=>
        (!select.value||c.medium===select.value)&&(!low.value||c.temperature_c!=null&&c.temperature_c>=low.valueAsNumber)
        &&(!high.value||c.temperature_c!=null&&c.temperature_c<=high.valueAsNumber))));
    display.replaceChildren();
    if(!visible.length){display.append(el('p','Среди загруженных строк совпадений нет.'));return;}
    if(sort>=0){
      const read=columns[sort][2]||columns[sort][1];
      visible.sort((a,b)=>{
        const x=read(a),y=read(b);
        return x==null||y==null ? Number(x==null)-Number(y==null)
          : direction*(typeof x==='number'?x-y:x.localeCompare(y,'ru'));
      });
    }
    const grid=el('table'),head=grid.createTHead().insertRow(),body=grid.createTBody();
    columns.forEach(([text],i)=>{
      const th=el('th');
      th.append(button(text+(sort===i?(direction===1?' ↑':' ↓'):' ↕'),()=>{
        direction=sort===i?-direction:1;sort=i;show();
      },'text'));head.append(th);
    });
    for(const r of visible){
      const tr=body.insertRow();tr.className='clickable';
      let extra;
      function toggle(){
        if(extra){extra.remove();extra=null;}
        else {
          extra=body.insertRow(tr.sectionRowIndex+1);
          const cell=extra.insertCell();cell.colSpan=columns.length;cell.className='expanded';cell.append(record(r));
        }
        toggleBtn.textContent=(extra?'▾ ':'▸ ')+columns[0][1](r);
        toggleBtn.setAttribute('aria-expanded',!!extra);tr.classList.toggle('active',!!extra);
      }
      const toggleBtn=button('▸ '+columns[0][1](r),toggle,'text');
      toggleBtn.setAttribute('aria-expanded','false');
      tr.insertCell().append(toggleBtn);
      for(const [,fmt] of columns.slice(1))tr.insertCell().textContent=fmt(r);
      tr.onclick=toggle;
    }
    const scroll=el('div',null,'scroll');scroll.append(grid);
    display.append(scroll);
    if(visible.length>1)display.append(downloads(visible),stats(visible));
  }
  if(rows.length>1)container.append(el('div','Фильтры по загруженным строкам','note'),controls);
  controls.oninput=show;container.append(display);show();return container;
}
