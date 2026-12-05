/* Email sign-up for the Free MTD Ready Kit. Posts only the fields the live Brevo form accepts
   (EMAIL, locale, email_address_check) to config/email.json's form_action.
   Progressive enhancement: without JavaScript the form posts normally to Brevo, which shows
   its own confirmation page. With JavaScript, we send the same POST with fetch and show the
   success message inline. If fetch cannot be sent, we fall back to a normal POST.
   The request is cross-origin, so a resolved fetch means the request was sent; the confirmation
   email is what actually opts the address in. Nothing is stored in the browser. */
(function(){
 function $(s,r){return (r||document).querySelector(s)}
 function track(role){try{if(window.mtdTrack)window.mtdTrack('signup:'+(role||'none')+':'+location.pathname,'Email sign-up'+(role?' ('+role+')':''))}catch(e){}}
 function showSuccess(f){
  f.classList.add('done');
  var ok=$('.signup-ok',f.parentNode);
  if(ok){ok.hidden=false;if(ok.focus)ok.focus()}
  f.hidden=true;
 }
 [].slice.call(document.querySelectorAll('form.signup-form[data-live="1"]')).forEach(function(f){
  var msg=$('.signup-msg',f),btn=$('button[type=submit]',f),busy=false;
  function show(t,cls){if(!msg)return;msg.textContent=t;msg.className='signup-msg '+(cls||'');}
  f.addEventListener('submit',function(e){
   if(busy){e.preventDefault();return}
   var em=$('input[type=email]',f),hp=f.querySelector('[data-hp]');
   if(hp&&hp.value){e.preventDefault();showSuccess(f);return}
   if(!em||!em.value.trim()||!em.checkValidity()){
    e.preventDefault();
    show('Please check your email address.','err');
    if(em)em.focus();
    return;
   }
   if(typeof fetch!=='function')return;
   e.preventDefault();
   busy=true;
   var old=btn?btn.textContent:'';
   if(btn){btn.disabled=true;btn.textContent='Sending\u2026'}
   show('');
   var rr=f.querySelector('input[data-k=role]:checked'),role=rr?rr.getAttribute('data-role'):'';
   fetch(f.action,{method:'POST',mode:'no-cors',body:new FormData(f)}).then(function(){
     track(role);
     showSuccess(f);
   }).catch(function(){
     f.submit();
   }).then(function(){
     busy=false;
     if(btn){btn.disabled=false;btn.textContent=old}
   });
  });
 });
})();
