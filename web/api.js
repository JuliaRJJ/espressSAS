export function el(tag, text, cls) {
  const x = document.createElement(tag);
  if (text != null) x.textContent = text;
  if (cls) x.className = cls;
  return x;
}
export async function get(path, params={}, body) {
  const url = new URL(path, location.origin);
  for (const [k,v] of Object.entries(params)) if (v != null) url.searchParams.set(k,v);
  const response = await fetch(url, body ? {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)} : {});
  const data = await response.json();
  if (!response.ok) throw Error(typeof data.detail === 'string' ? data.detail : 'Проверьте параметры запроса.');
  return data;
}
export function button(text, fn, cls='light') {
  const b = el('button',text,cls);
  b.type='button';
  b.onclick=async event=>{
    event.stopPropagation();
    b.disabled=true;
    try { await fn(b); }
    catch (e) { b.after(el('span', e.message,'error')); }
    finally { b.disabled=false; }
  };
  return b;
}
export function section(title, content, open=false) {
  const d=el('details');
  d.append(el('summary',title));
  if (typeof content==='function') {
    d.ontoggle=async()=>{
      if (!d.open) return;
      d.ontoggle=null;
      const box=el('div','Загрузка…');
      d.append(box);
      try { box.replaceChildren(await content()); }
      catch(e) { box.textContent=e.message; box.className='error'; }
    };
  } else d.append(content);
  d.open=open;
  return d;
}
export function fields(obj) {
  const list=el('dl');
  for(const [name,value] of Object.entries(obj)) {
    if(value == null || value==='') continue;
    const dd=el('dd');
    dd.append(value instanceof Node ? value : String(value));
    list.append(el('dt',name),dd);
  }
  return list;
}
export function link(text,url) {
  if(!/^https?:\/\//i.test(url)) return el('span',text);
  return Object.assign(el('a',text),{href:url,target:'_blank',rel:'noopener noreferrer'});
}
export function source(s) {
  return link(s.identifier || s.title || s.uid, s.url || (s.identifier?.startsWith('10.') ? 'https://doi.org/'+s.identifier : ''));
}
export const json = x=>el('pre',JSON.stringify(x,null,2));
export const flex = (...nodes)=>{const a=el('div',null,'flex'); a.append(...nodes);return a;};
