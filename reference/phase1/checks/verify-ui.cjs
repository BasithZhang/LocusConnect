/* A minimal DOM harness for interaction wiring. This is not browser or visual QA. */
'use strict';
const fs=require('node:fs');const vm=require('node:vm');const assert=require('node:assert/strict');
const html=fs.readFileSync(__dirname+'/../dist/index.html','utf8');
const registry=new Map();
class Element {
  constructor(tag='div',id=''){this.tagName=tag;this.id=id;this.attributes={};this.listeners={};this.children=[];this.style={};this.dataset={};this.hidden=false;this.disabled=false;this.value='';this.validity={valid:true};this._class='';this._html='';this._text='';}
  get className(){return this._class;} set className(v){this._class=v;}
  get classList(){const node=this;return {toggle(name,on){const s=new Set(node._class.split(/\s+/).filter(Boolean));const active=on===undefined?!s.has(name):on;if(active)s.add(name);else s.delete(name);node._class=[...s].join(' ');return active;},add(name){this.toggle(name,true);},remove(name){this.toggle(name,false);},contains(name){return node._class.split(/\s+/).includes(name);}};}
  set innerHTML(v){this._html=String(v);parseElements(this._html);}
  get innerHTML(){return this._html;}
  set textContent(v){this._text=String(v);}get textContent(){return this._text;}
  setAttribute(k,v){this.attributes[k]=String(v);if(k==='class')this.className=String(v);if(k==='id'){this.id=String(v);registry.set(this.id,this);}}
  getAttribute(k){return this.attributes[k];}removeAttribute(k){delete this.attributes[k];}
  append(...nodes){this.children.push(...nodes);for(const node of nodes)if(node.id)registry.set(node.id,node);}
  addEventListener(type,fn){(this.listeners[type]||=[]).push(fn);}
  dispatch(type,data={}){for(const fn of this.listeners[type]||[])fn({target:this,preventDefault(){},...data});}
  focus(){}
}
function parseElements(source){for(const match of source.matchAll(/<([a-z][\w-]*)([^>]*\bid="([^"]+)"[^>]*)>/gi)){
  const el=new Element(match[1],match[3]);
  for(const attr of match[2].matchAll(/([\w-]+)="([^"]*)"/g)){
    el.setAttribute(attr[1],attr[2]);if(attr[1]==='value')el.value=attr[2];
  }registry.set(el.id,el);
}}
parseElements(html);
const navs=[...html.matchAll(/<a[^>]*data-page="([^"]+)"[^>]*>/g)].map(m=>{const e=new Element('a');e.dataset.page=m[1];return e;});
const document={getElementById(id){assert.ok(registry.has(id),'Missing DOM target: '+id);return registry.get(id);},querySelectorAll(selector){assert.equal(selector,'[data-page]');return navs;},createElement:t=>new Element(t),createElementNS:(_ns,t)=>new Element(t),title:''};
let now=0;const timers=[];const windowListeners={};
const context={document,location:{hash:''},performance:{now:()=>now},console,Map,Set,Number,Object,String,Math,JSON,Array,setInterval(fn,ms){timers.push({fn,ms});return timers.length;},clearInterval(){},window:{LocusDemo:require('../dist/model.js'),addEventListener(t,fn){windowListeners[t]=fn;},scrollTo(){}}};
vm.runInNewContext(fs.readFileSync(__dirname+'/../dist/app.js','utf8'),context,{filename:'app.js'});
const $=id=>document.getElementById(id);
assert.equal($('tag-markers').children.length,5);
assert.equal($('occupancy-A').textContent,'2');assert.equal($('occupancy-B').textContent,'2');assert.equal($('occupancy-C').textContent,'1');
assert.equal(($('test-catalog').innerHTML.match(/<tr>/g)||[]).length,20);
assert.equal(($('test-catalog').innerHTML.match(/Not run yet/g)||[]).length,20);
assert.equal($('page-live').hidden,false);assert.equal($('page-experiments').hidden,true);
for(const page of ['experiments','configuration','live']){context.location.hash='#'+page;windowListeners.hashchange();assert.equal($('page-'+page).hidden,false);}
for(const [scenario,expected] of [['convergence',[3,2,0]],['narrow',[1,1,3]],['dispersed',[2,2,1]]]){
  $('scenario-select').value=scenario;$('scenario-select').dispatch('change');
  $('start-button').dispatch('click');
  for(let i=0;i<48;i++){now+=500;timers.find(t=>t.ms===500).fn();}
  assert.equal($('elapsed-time').textContent,'00:24.0');
  for(const [i,z] of ['A','B','C'].entries())assert.equal($('occupancy-'+z).textContent,String(expected[i]));
  assert.equal($('tag-markers').children.length,5);
  const textBefore=$('tag-detail').textContent;$('pause-button').dispatch('click');
  timers.find(t=>t.ms===500).fn();assert.equal($('tag-detail').textContent,textBefore);assert.equal($('freshness').textContent,'Browser frame: Paused');
  $('reset-button').dispatch('click');assert.equal($('elapsed-time').textContent,'00:00.0');assert.equal($('event-counter').textContent,'0 events');
}
$('tag-markers').children[4].dispatch('click');assert.ok($('tag-detail').textContent.startsWith('tag_05'));
$('threshold-input').value='0.05';$('threshold-form').dispatch('submit');assert.equal($('threshold-label').textContent,'D > 0.05 participants/m²');assert.equal($('event-counter').textContent,'0 events');
$('threshold-input').value='';$('threshold-form').dispatch('submit');assert.equal($('threshold-input').getAttribute('aria-invalid'),'true');
assert.equal(($('test-catalog').innerHTML.match(/Not run yet/g)||[]).length,20);
assert.ok(html.includes('Not run yet · n = 0 cases'));
console.log('OK  DOM harness: navigation, five markers, all scenario keyframes, playback, selection, threshold validation, and empty research results.');
console.log('LIMIT: No browser layout, paint, assistive-technology, or screenshot verification was performed.');
