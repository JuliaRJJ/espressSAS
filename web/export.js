import {button,flex,el} from './api.js';
import {medium,title,flag} from './formatters.js';
const safe=v=>typeof v==='string' && /^[\s]*[=+@-]/.test(v) ? "'"+v : v??'';
function matrix(rows) {
  return [['ПАВ','Свойство','Значение','Единица','Температура °C','Среда','Добавки','Расчётное','Источники','ID'],
    ...rows.map(r=>[title(r),r.property_code,r.value,r.unit,
      ...['temperature_c','medium','additives_raw'].map(k=>r.conditions.map(c=>k==='medium'?medium(c[k]):c[k]??'—').join(' | ')),
      flag(r.is_calculated),r.sources.map(s=>s.identifier||s.uid).join(' | '),r.measurement_uid].map(safe))];
}
export function downloads(rows,params) {
  const csv=button('CSV',()=>{
    const data=matrix(rows).map(row=>row.map(v=>'"'+String(v).replaceAll('"','""')+'"').join(';')).join('\r\n');
    const a=el('a');
    a.href=URL.createObjectURL(new Blob(['\ufeff'+data],{type:'text/csv;charset=utf-8'}));
    a.download='measurements.csv';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),5000);
  });
  const copy=button('Копировать',async b=>{
    const data=matrix(rows).map(row=>row.map(v=>String(v).replace(/[\r\n\t]/g,' ')).join('\t')).join('\n');
    if(navigator.clipboard) await navigator.clipboard.writeText(data);
    else {const box=el('textarea',data);b.after(box);box.select();return;}
    b.textContent='Скопировано';
  });
  const bar=flex(el('span','На экране · '+rows.length,'note'),csv,copy);
  if(params) bar.append(button('Excel',()=>{location.href='/export?'+new URLSearchParams(params);}));
  return bar;
}
