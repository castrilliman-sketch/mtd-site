(function(){
 var t=document.getElementById('dir');if(!t)return;
 var rows=[].slice.call(t.querySelectorAll('tbody tr[data-name]')),grps=[].slice.call(t.querySelectorAll('tr.grp')),q=document.getElementById('q'),cnt=document.getElementById('count');
 var boxes=[].slice.call(document.querySelectorAll('[data-f]')),aud=document.getElementById('aud');
 var jct=document.getElementById('joint-col-toggle');
 function jointCol(show){t.classList.toggle('hide-joint',!show);if(jct)jct.checked=show}
 if(jct)jct.addEventListener('change',function(){jointCol(jct.checked)});
 boxes.forEach(function(b){if(b.getAttribute('data-f')==='joint')b.addEventListener('change',function(){if(b.checked)jointCol(true)})});
 function apply(){
  var s=(q.value||'').toLowerCase().trim(),n=0;
  var on=boxes.filter(function(b){return b.checked}).map(function(b){return b.getAttribute('data-f')});
  rows.forEach(function(r){
   var ok=(!s||r.getAttribute('data-name').indexOf(s)>-1);
   for(var i=0;ok&&i<on.length;i++){if(r.getAttribute('data-'+on[i])!=='1')ok=false}
   if(ok&&aud&&aud.value&&r.getAttribute('data-aud').indexOf(aud.value)<0)ok=false;
   r.hidden=!ok;if(ok)n++;
  });
  grps.forEach(function(g){var k=g.getAttribute('data-grp');g.hidden=!rows.some(function(r){return !r.hidden&&r.getAttribute('data-group')===k})});
  var hmrc=cnt.getAttribute('data-hmrc')||String(rows.length);
  var priced=cnt.getAttribute('data-price-checked');
  var line=n+' of '+hmrc+' HMRC-recognised products shown';
  if(priced) line+='. '+priced+' of '+hmrc+' are price-checked';
  cnt.textContent=line;
  var p=new URLSearchParams();if(s)p.set('q',s);on.forEach(function(f){p.append('f',f)});if(aud&&aud.value)p.set('aud',aud.value);if(pcf&&!pcf.checked)p.set('pcf','0');
  history.replaceState(null,'',p.toString()?'?'+p+'#directory':location.pathname);
 }
 q.addEventListener('input',apply);boxes.forEach(function(b){b.addEventListener('change',apply)});if(aud)aud.addEventListener('change',apply);
 // sorting: price-checked first (toggle, on by default), then the chosen column (default A-Z)
 var pcf=document.getElementById('pcf'),sk='name',sd=1,userSort=false;
 function cmp(a,b){
  if(pcf&&pcf.checked){var ca=+a.getAttribute('data-checked'),cb=+b.getAttribute('data-checked');if(ca!==cb)return cb-ca}
  if(!userSort){var oa=+a.getAttribute('data-ord')||0,ob=+b.getAttribute('data-ord')||0;if(oa!==ob)return oa-ob}
  var x=a.getAttribute('data-s-'+sk),y=b.getAttribute('data-s-'+sk);var nx=parseFloat(x),ny=parseFloat(y);
  var r=((!isNaN(nx)&&!isNaN(ny))?(nx-ny):x.localeCompare(y))*sd;
  if(r===0&&sk!=='name')r=a.getAttribute('data-s-name').localeCompare(b.getAttribute('data-s-name'));
  return r;
 }
 function resort(){rows.sort(cmp);rows.forEach(function(r){t.querySelector('tbody.g-'+r.getAttribute('data-group')).appendChild(r)})}
 [].slice.call(t.tHead.querySelectorAll('th[data-k]')).forEach(function(th){
  th.querySelector('button').addEventListener('click',function(){
   userSort=true;
   var k=th.getAttribute('data-k');sd=(sk===k&&th.getAttribute('aria-sort')==='ascending')?-1:1;sk=k;
   [].slice.call(t.tHead.querySelectorAll('th')).forEach(function(h){h.setAttribute('aria-sort','none')});
   th.setAttribute('aria-sort',sd===1?'ascending':'descending');
   resort();
  });
 });
 if(pcf)pcf.addEventListener('change',function(){resort();apply()});
 // quick-start chips
 [].slice.call(document.querySelectorAll('[data-preset]')).forEach(function(c){
  c.addEventListener('click',function(){
   var pr=c.getAttribute('data-preset').split(',');boxes.forEach(function(b){b.checked=pr.indexOf(b.getAttribute('data-f'))>-1});
   [].slice.call(document.querySelectorAll('[data-preset]')).forEach(function(o){o.setAttribute('aria-pressed',o===c)});
   apply();document.getElementById('directory').scrollIntoView({behavior:(window.matchMedia&&matchMedia('(prefers-reduced-motion: reduce)').matches?'auto':'smooth')});
  });
 });
 // restore from URL
 var p=new URLSearchParams(location.search);if(p.get('q'))q.value=p.get('q');
 var fs=p.getAll('f');boxes.forEach(function(b){if(fs.indexOf(b.getAttribute('data-f'))>-1)b.checked=true});if(aud&&p.get('aud'))aud.value=p.get('aud');
 if(pcf&&p.get('pcf')==='0')pcf.checked=false;
 if(fs.indexOf('joint')>-1)jointCol(true);
 resort();apply();
})();
