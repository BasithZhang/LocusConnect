/* Preview engineering checks, NOT HW3 research experiments. */
'use strict';
const assert = require('node:assert/strict');
const { zoneAt, analyze, positions, Session, IDS } = require('../dist/model.js');
const checks = [];
function check(name, fn) { fn(); checks.push(name); console.log('OK  ' + name); }
check('Inclusive/exclusive boundaries and invalid input', () => {
  for (const [x,y,expected] of [[0,0,'A'],[3.999,5.999,'A'],[4,2,'B'],[9.999,2,'B'],[10,2,'C'],[11.999,5.999,'C'],[12,2,'outside'],[1,6,'outside'],[-.01,2,'outside'],[1,-.01,'outside'],[NaN,2,'invalid'],[null,2,'invalid'],[1,undefined,'invalid']]) assert.equal(zoneAt(x,y),expected);
});
check('Outside and invalid points are reported without silent replacement', () => {
  const points=IDS.map((id,i)=>({id,x:[1,4,10,12,NaN][i],y:2}));
  const a=analyze(points,.1);
  assert.deepEqual(a.zones.map(z=>z.occupancy),[1,1,1]);
  assert.equal(a.outside,1);assert.equal(a.invalid,1);
  assert.throws(()=>analyze(points.slice(1),.1));
  assert.throws(()=>analyze(points.map(t=>({...t,id:'tag_01'})),.1));
});
check('Unrounded strict comparison, including equality', () => {
  const points=positions('dispersed',0);
  const state=analyze(points,1/12);
  assert.equal(state.zones[0].exceeded,false);
  assert.equal(state.zones[2].exceeded,false);
  assert.equal(analyze(points,.08).zones[0].exceeded,true);
});
check('All three 24-second reference keyframes match Phase 0', () => {
  for(const [scenario,counts,exceeded] of [['dispersed',[2,2,1],[]],['convergence',[3,2,0],['A']],['narrow',[1,1,3],['C']]]){
    const state=analyze(positions(scenario,24),.1);
    assert.deepEqual(state.zones.map(z=>z.occupancy),counts);
    assert.deepEqual(state.zones.filter(z=>z.exceeded).map(z=>z.id),exceeded);
  }
});
check('Each 2 Hz frame has five distinct in-room tags; density matches occupancy', () => {
  for(const scenario of ['dispersed','convergence','narrow'])for(let f=0;f<=192;f++){
    const state=analyze(positions(scenario,f/2),.1);
    assert.equal(new Set(state.tags.map(t=>t.id)).size,5);
    assert.equal(state.outside,0);assert.equal(state.invalid,0);
    assert.equal(state.zones.reduce((s,z)=>s+z.occupancy,0),5);
    for(const z of state.zones)assert.equal(z.density,z.occupancy/z.area);
  }
});
check('Paths repeat from the seed, move, and have no large sample jumps', () => {
  for(const scenario of ['dispersed','convergence','narrow']){
    assert.deepEqual(positions(scenario,0),positions(scenario,48));
    assert.deepEqual(positions(scenario,19,9),positions(scenario,19,9));
    assert.notDeepEqual(positions(scenario,0),positions(scenario,4));
    for(let f=1;f<=96;f++){
      const previous=positions(scenario,(f-1)/2),next=positions(scenario,f/2);
      for(let i=0;i<5;i++)assert.ok(Math.hypot(next[i].x-previous[i].x,next[i].y-previous[i].y)<.55);
    }
  }
});
check('Start, pause, resume, reset, and scenario reset preserve their contracts', () => {
  const s=new Session();s.tick();assert.equal(s.elapsed,0);
  s.start();s.tick();assert.equal(s.elapsed,.5);
  s.pause();const frozen=JSON.stringify(s.state);s.tick();assert.equal(JSON.stringify(s.state),frozen);
  s.start();s.tick();assert.equal(s.elapsed,1);
  s.setScenario('narrow');assert.equal(s.elapsed,0);assert.equal(s.running,false);assert.equal(s.events.length,0);
  s.start();for(let i=0;i<48;i++)s.tick();assert.ok(s.events.length>0);
  s.reset();assert.equal(s.events.length,0);assert.equal(s.elapsed,0);assert.equal(s.state.exceeded,0);
});
check('Only state transitions create alert events, with exceeded and cleared states', () => {
  const s=new Session();s.setScenario('convergence');s.start();
  for(let i=0;i<48;i++)s.tick();
  assert.deepEqual(s.events.map(e=>[e.zone,e.kind]),[['A','EXCEEDED']]);
  const n=s.events.length;for(let i=0;i<8;i++)s.tick();assert.equal(s.events.length,n);
  for(let i=0;i<40;i++)s.tick();
  assert.deepEqual(s.events.map(e=>[e.zone,e.kind]),[['A','EXCEEDED'],['A','CLEARED']]);
});
check('Threshold reconfiguration resets the session without fabricated movement events', () => {
  const s=new Session();s.setScenario('narrow');s.start();for(let i=0;i<48;i++)s.tick();
  s.configure(.05);assert.equal(s.elapsed,0);assert.equal(s.running,false);assert.equal(s.events.length,0);
  assert.equal(s.state.exceeded,3);
  for(const bad of [NaN,-1,0,.51,Infinity])assert.throws(()=>s.configure(bad));
});
console.log('\n'+checks.length+' preview engineering check groups passed. No HW3 research results were generated.');
