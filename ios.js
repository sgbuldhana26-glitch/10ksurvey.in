/* iPhone / iPad support. Does nothing on other devices. */
(function(){
var ua=navigator.userAgent,
  ios=/iPhone|iPad|iPod/.test(ua)||(navigator.platform==="MacIntel"&&navigator.maxTouchPoints>1);
if(!ios)return;
var home=navigator.standalone===true||matchMedia("(display-mode: standalone)").matches;

/* Stop Safari zooming in when a field is tapped */
var st=document.createElement("style");
st.textContent="input:not([type=checkbox]):not([type=radio]):not([type=range]),select,textarea{font-size:16px!important}"+
 "button,a{touch-action:manipulation}"+
 ".iosbar{position:fixed;left:12px;right:12px;bottom:calc(12px + env(safe-area-inset-bottom,0px));z-index:2147483647;background:#1c1c1e;color:#fff;border-radius:14px;padding:12px 14px;font:15px/1.4 -apple-system,sans-serif;display:flex;gap:10px;align-items:center}"+
 ".iosbar span{flex:1;word-break:break-word}.iosbar button{border:0;border-radius:9px;padding:9px 12px;font:600 15px -apple-system,sans-serif;background:#30d158;color:#000}.iosbar button.x{background:#3a3a3c;color:#fff}";
document.head.appendChild(st);

function bar(text,label,fn){
  var d=document.createElement("div");d.className="iosbar";
  var s=document.createElement("span");s.textContent=text;d.appendChild(s);
  if(label){var b=document.createElement("button");b.type="button";b.textContent=label;b.onclick=function(){d.remove();fn()};d.appendChild(b)}
  var x=document.createElement("button");x.type="button";x.className="x";x.textContent="✕";x.setAttribute("aria-label","Close");x.onclick=function(){d.remove();if(!label)try{localStorage.setItem("iosHint","1")}catch(e){}};d.appendChild(x);
  document.body.appendChild(d);
}

/* Save PDF / Excel / backup files through the iOS share sheet */
var click=HTMLAnchorElement.prototype.click;
HTMLAnchorElement.prototype.click=function(){
  var a=this,name=a.download,href=a.href;
  if(!name||href.indexOf("blob:")!==0||!navigator.canShare)return click.call(a);
  fetch(href).then(function(r){return r.blob()}).then(function(b){
    var f=new File([b],name,{type:b.type||"application/octet-stream"});
    function plain(){var l=document.createElement("a");l.href=URL.createObjectURL(f);l.download=name;document.body.appendChild(l);click.call(l);l.remove()}
    if(!navigator.canShare({files:[f]}))return plain();
    function send(){return navigator.share({files:[f]})}
    send().catch(function(e){
      if(e.name==="AbortError")return;
      bar(name+" is ready","Save",function(){send().catch(function(e){if(e.name!=="AbortError")plain()})});
    });
  }).catch(function(){click.call(a)});
};

/* iOS greys out KML/KMZ/GPX/JSON files when "accept" is set */
document.addEventListener("click",function(e){
  var t=e.target;
  if(t&&t.type==="file"&&(t.id==="fmImpF"||t.id==="bkFile"))t.removeAttribute("accept");
},true);

/* Install hint (iOS has no automatic install prompt) */
addEventListener("load",function(){
  var seen;try{seen=localStorage.getItem("iosHint")}catch(e){}
  if(!home&&!seen)bar("Install on iPhone: tap Share, then “Add to Home Screen”.");
});
})();
