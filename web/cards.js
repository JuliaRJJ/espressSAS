import {button,el,get,section,fields,link,source,flex,json} from './api.js';
import {title,kind,flag,prop} from './formatters.js';
import {table} from './tables.js';

const url=id=>'/samples/'+encodeURIComponent(id);
const profile=document.querySelector('#profile');

function components(info){
  const box=el('div');
  if(info.sample.formulation_components)box.append(fields({'Состав по исходной записи':info.sample.formulation_components}));
  if(!info.components.length)box.append(el('p','В графе нет привязанного соединения.'));
  for(const c of info.components){
    box.append(el('strong',c.name||c.uid),fields({
      'Формула':c.formula,'Молекулярная масса, г/моль':c.molecular_weight,'CAS':c.cas_all||c.cas,
      'Класс ПАВ':c.surfactant_class,'Доля компонента':c.fraction==null?null:c.fraction_kind==='pure'?'100%':c.fraction,
      'Название IUPAC':c.iupac_name,'PubChem':c.pubchem_cid?link(c.pubchem_title||'CID '+c.pubchem_cid,
        'https://pubchem.ncbi.nlm.nih.gov/compound/'+encodeURIComponent(c.pubchem_cid)):null,
      'Формальный заряд':c.formal_charge,'Смесь':flag(c.is_mixture),'Нет противоиона':flag(c.counterion_missing),
      'Акцепторы H-связей':c.hba,'Доноры H-связей':c.hbd,'TPSA, Å²':c.tpsa,'Вращаемые связи':c.rotatable_bonds,
      'XLogP':c.xlogp,'ID':c.uid}));
    if(c.canonical_smiles)box.append(section('Структура молекулы',()=>{
      const v=el('div'),image=el('img');
      image.alt='Структура '+c.name;
      image.onerror=()=>image.replaceWith(el('p','Структуру не удалось отобразить.'));
      image.src='/compounds/'+encodeURIComponent(c.uid)+'/structure.png';
      v.append(image,fields({'SMILES':c.canonical_smiles,'InChI':c.inchi,'InChIKey':c.inchi_key_full}));return v;
    }));
    if(c.synonyms)box.append(section('Синонимы',el('p',String(c.synonyms).split(' | ').join(' · '))));
  }
  return box;
}
function sources(info){
  const box=el('div');
  if(!info.sources.length) box.append(el('p','Источники не указаны.'));
  for(const {source:s,n} of info.sources){
    box.append(flex(source(s),el('span','Измерений в источнике для образца — '+n,'note')));
    box.append(section('Другие образцы из этого источника',async()=>{
      const list=el('div');let offset=0;
      async function more(){
        const data=await get('/sources/'+encodeURIComponent(s.uid)+'/samples',{offset,limit:20});
        next.remove();offset+=data.length;
        for(const x of data)if(x.uid!==info.sample.uid)list.append(flex(button(x.name||x.uid,()=>openProfile(x.uid),'text'),el('span','× '+x.n,'note')));
        if(data.length===20)list.append(next);
        if(!list.childElementCount)list.append(el('p','Других образцов нет.'));
      }
      const next=button('Показать ещё',more);
      await more();return list;
    }));
  }
  return box;
}

async function propertyPage(uid,code,n){
  const box=el('div'),rows=[];
  async function more(){
    const page=await get('/measurements',{sample:uid,property:code,limit:10,offset:rows.length});
    rows.push(...page.items);box.replaceChildren(table(rows));
    if(page.has_more)box.append(button('Ещё 10 из '+n,more));
  }
  await more();return box;
}

function details(info,intent){
  const body=el('div');
  const chem=section('Состав и химические характеристики · '+info.components.length,()=>components(info),['compound','profile'].includes(intent));
  const refs=section('Источники и публикации · '+info.sources.length,()=>sources(info),intent==='sources');
  const props=el('div');
  for(const {code,n} of info.properties) props.append(section(prop(code)+' · '+n,()=>propertyPage(info.sample.uid,code,n)));
  if(!info.properties.length)props.append(el('p','Измерений нет.'));
  const all=section('Все свойства без фильтров · '+info.properties.length,props,['properties','profile'].includes(intent));
  body.append(...(intent==='sources'?[refs,all,chem]:intent==='properties'?[all,chem,refs]:[chem,all,refs]));
  return body;
}

export async function openProfile(uid){
  const info=await get(url(uid));
  const card=el('article');
  card.append(el('h2',info.sample.name||uid),el('p',kind(info.sample.kind),'note'),details(info,'profile'),
              section('Данные образца JSON',json(info)));
  profile.querySelector('div').replaceChildren(card);
  if(!profile.open)profile.showModal();
  profile.scrollTop=0;
}

export function profileCard(info,intent){
  const node=el('article');
  node.append(el('h2',info.sample.name||info.sample.uid),details(info,intent));
  return node;
}

export function card(rows,filters,matching,intent,info){
  const first=rows[0],uid=first.sample?.uid;
  const node=el('article'),heading=el('h2'),meta=el('p',null,'note'),extra=el('div'),content=el('div');
  heading.append(uid?button(title(first),()=>openProfile(uid),'text'):title(first));
  node.append(heading,meta);
  const measurementFirst=['measurements','samples'].includes(intent);
  node.append(...(measurementFirst?[content,extra]:[extra,content]));
  let total=null;
  const values=rows.slice();
  function draw(){
    meta.textContent=[kind(first.sample?.kind), 'Показано '+values.length+' из '+matching+' по запросу',
      total==null?null:'Всего измерений у образца — '+total].filter(Boolean).join(' · ');
    const groups=new Map();
    for(const r of values){
      if(!groups.has(r.property_code))groups.set(r.property_code,[]);
      groups.get(r.property_code).push(r);
    }
    content.replaceChildren();
    for(const [code,items] of groups){
      const label=prop(code)+' · '+items.length;
      if(groups.size===1&&measurementFirst)content.append(el('h3',label),table(items));
      else content.append(section(label,()=>table(items),code===filters.property));
    }
    if(uid&&values.length<matching){
      const load=async all=>{
        for(const b of actions.querySelectorAll('button'))b.disabled=true;
        try{
          // A global page may start midway through this sample.
          const combined=new Map(values.map(r=>[r.measurement_uid,r]));
          const wanted=all?matching:Math.min(matching,values.length+10);
          let offset=0;
          while(combined.size<wanted){
            const page=await get('/measurements',{...filters,distinct_samples:false,sample:uid,limit:Math.min(100,wanted-combined.size),offset});
            for(const row of page.items)combined.set(row.measurement_uid,row);
            offset+=page.items.length;
            if(!page.has_more||!page.items.length)break;
          }
          values.splice(0,values.length,...combined.values());
          draw();
        }finally{for(const b of actions.querySelectorAll('button'))b.disabled=false;}
      };
      const actions=flex(button('Ещё до 10 по запросу',()=>load(false)),button('Все '+matching+' по запросу',()=>load(true)));
      content.append(actions);
    }
  }
  draw();
  if(uid)(info?Promise.resolve(info):get(url(uid))).then(info=>{
    total=info.properties.reduce((sum,p)=>sum+p.n,0);
    meta.textContent+=' · Всего измерений у образца — '+total;
    extra.append(details(info,intent));
  }).catch(e=>extra.append(el('p',e.message,'error')));
  return node;
}
