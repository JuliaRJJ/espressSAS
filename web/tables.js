import {button,el,flex} from './api.js';
import {medium,unit,num} from './formatters.js';
import {stats} from './charts.js';
import {measurementView} from './details.js';
import {downloads} from './export.js';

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
    ['Значение',r=>r.value_cat||num(r.value)+' '+unit(r.unit),r=>r.value],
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
          const cell=extra.insertCell();cell.colSpan=columns.length;cell.className='expanded';cell.append(measurementView(r));
        }
        toggleBtn.textContent=(extra?'▾ ':'▸ ')+columns[0][1](r);
        toggleBtn.setAttribute('aria-expanded',!!extra);tr.classList.toggle('active',!!extra);
      }
      const toggleBtn=button('▸ '+columns[0][1](r),toggle,'text');
      toggleBtn.setAttribute('aria-expanded','false');
      tr.insertCell().append(toggleBtn);
      for(const [,fmt] of columns.slice(1))tr.insertCell().textContent=fmt(r);
      tr.onclick=e=>{if(!e.target.closest('button,a,input,label'))toggle();};
    }
    const scroll=el('div',null,'scroll');scroll.append(grid);
    display.append(scroll);
    if(visible.length>1)display.append(downloads(visible),stats(visible));
  }
  if(rows.length>1)container.append(el('div','Фильтры по загруженным строкам','note'),controls);
  controls.oninput=show;container.append(display);show();return container;
}
