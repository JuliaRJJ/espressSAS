import {el,section,fields} from './api.js';
import {num,unit,medium} from './formatters.js';

function plot(points,xLabel,yLabel) {
  const xs=points.map(p=>p[0]),ys=points.map(p=>p[1]);
  const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');
  svg.setAttribute('viewBox','0 0 640 245');
  svg.setAttribute('role','img');
  svg.setAttribute('aria-label',yLabel+' · '+xLabel);
  function shape(tag,attrs,label) {
    const n=document.createElementNS(svg.namespaceURI,tag);
    for(const [k,v] of Object.entries(attrs)) n.setAttribute(k,v);
    if(label!=null)n.textContent=label;
    svg.append(n);return n;
  }
  const min=Math.min(...ys),max=Math.max(...ys),left=Math.min(...xs),right=Math.max(...xs);
  const label=(x,y,t,anchor='middle')=>shape('text',{x,y,fill:'#53637a','font-size':12,'text-anchor':anchor},t);
  label(10,15,yLabel,'start');
  for(let i=0;i<=(max===min?0:4);i++){
    const y=195-40*i;
    shape('line',{x1:100,x2:610,y1:y,y2:y,stroke:'#d5deeb'});
    label(92,y+4,num(+(min+(max-min)*i/4).toPrecision(5)),'end');
  }
  for(const [x,y,id] of points){
    const c=shape('circle',{cx:105+500*(x-left)/(right-left||1),cy:195-160*(y-min)/(max-min||1),r:4.5,fill:'#2154bd',opacity:.74});
    const tip=document.createElementNS(svg.namespaceURI,'title');
    tip.textContent=id+' · '+num(x)+' / '+num(y);c.append(tip);
  }
  label(105,215,num(left));label(605,215,num(right));label(355,235,xLabel);
  return svg;
}

export function stats(rows) {
  const box=el('div'), sets=new Map();
  for(const r of rows){
    if(r.value==null)continue;
    const key=r.unit||'Без единицы';
    if(!sets.has(key))sets.set(key,[]);
    sets.get(key).push(r);
  }
  for(const [u,group] of sets){
    const values=group.map(r=>r.value).sort((a,b)=>a-b), n=values.length;
    const middle=Math.floor(n/2);
    box.append(el('strong',unit(u)),fields({'Значений':n,'Источников':new Set(group.flatMap(r=>r.sources.map(s=>s.uid))).size,
      'Минимум':num(values[0]),'Максимум':num(values[n-1]),'Медиана':num((values[middle]+values[Math.floor((n-1)/2)])/2),
      'Среднее':num(values.reduce((a,b)=>a+b,0)/n)}));
    const series=new Map();
    for(const r of group){
      if(r.conditions.length!==1)continue;
      const {uid,legacy_id,temperature_c,...rest}=r.conditions[0];
      if(temperature_c==null)continue;
      const k=JSON.stringify([r.is_calculated,Object.entries(rest).sort()]);
      if(!series.has(k))series.set(k,[]);
      series.get(k).push([temperature_c,r.value,r.measurement_uid]);
    }
    const temps=group.flatMap(r=>r.conditions.map(c=>c.temperature_c)).filter(t=>t!=null);
    if(temps.length) box.append(el('p','Температура от '+num(Math.min(...temps))+' до '+num(Math.max(...temps))+' °C','note'));
    if(n>1){
      box.append(el('p','Условия могут различаться. Точки показывают отдельные записи, без интерполяции.','note'),
        plot(group.map((r,i)=>[i+1,r.value,r.measurement_uid]),'Номер значения',unit(u)));
      const media=new Map();
      for(const r of group){
        if(r.conditions.length!==1||!r.conditions[0].medium)continue;
        const key=medium(r.conditions[0].medium);
        if(!media.has(key))media.set(key,[]);
        media.get(key).push(r.value);
      }
      if(media.size>1){
        box.append(el('strong','Диапазон по средам'));
        for(const [name,vals] of media){
          box.append(el('p',name+' · '+num(Math.min(...vals))+' – '+num(Math.max(...vals))+' '+unit(u)+' · n = '+vals.length,'note'));
        }
      }
      for(const pts of series.values())if(new Set(pts.map(p=>p[0])).size>1){
        const c=group.find(r=>r.measurement_uid===pts[0][2]).conditions[0];
        box.append(el('p',[medium(c.medium),c.additives_raw].filter(Boolean).join(' · ')),plot(pts,'Температура, °C',unit(u)));
      }
    }
  }
  return section('Статистика и графики по видимым строкам',box);
}
