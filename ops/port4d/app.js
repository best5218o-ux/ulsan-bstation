/* 울산항 4D 시간 지도. 시각 하나(cur)가 바다·배·부두·판정을 모두 정한다. */
(async()=>{
const $=i=>document.getElementById(i),HR=36e5,D=await (await fetch('port.json')).json(),d=D.d,still=matchMedia('(prefers-reduced-motion:reduce)').matches;
const ts=s=>+new Date(s.replace(' ','T').slice(0,16)+(s.length<14?':00':'')+'+09:00'),P0=ts(d.t0),NP=d.n,PE=P0+(NP-1)*HR;let F0,NF,FE,NOW,preEnd,warnEnd,occNow,auto=false;
const kst=t=>new Date(t+9*HR),z2=n=>String(n).padStart(2,'0'),iso=t=>kst(t).toISOString().slice(0,10),dayS=t=>{const k=kst(t);return `${k.getUTCFullYear()}년 ${k.getUTCMonth()+1}월 ${k.getUTCDate()}일`},hm=t=>{const k=kst(t);return `${k.getUTCHours()}시`},mdh=t=>{const k=kst(t);return `${k.getUTCMonth()+1}월 ${k.getUTCDate()}일 ${k.getUTCHours()}시`};
/* 자동 갱신: 수집기가 5분마다 올리는 실시간 자료와 외해 예보를 받는다. 못 받으면 함께 든 자료를 그대로 쓴다. */
const LIVE='https://raw.githubusercontent.com/best5218o-ux/ulsan-bstation/live/live.json',Q='latitude=35.3453&longitude=129.8414&forecast_days=8&timezone=Asia%2FSeoul';
const jget=async u=>{const c=new AbortController(),t=setTimeout(()=>c.abort(),12e3);try{const r=await fetch(u,{signal:c.signal,cache:'no-store'});if(!r.ok)throw 0;return await r.json()}finally{clearTimeout(t)}};
async function pull(){const[a,b,c]=await Promise.allSettled([jget(LIVE+'?t='+Math.floor(Date.now()/6e4)),jget('https://marine-api.open-meteo.com/v1/marine?'+Q+'&hourly=wave_height'),jget('https://api.open-meteo.com/v1/forecast?'+Q+'&hourly=wind_speed_10m,wind_direction_10m&wind_speed_unit=ms')]);
  if(a.status!='fulfilled'||b.status!='fulfilled'||c.status!='fulfilled')return false;const L=a.value,o=L.obs?.['22189'],m=b.value.hourly,w=c.value.hourly;if(!L.generated||!Array.isArray(L.ships)||!o||!m?.time||!w?.time)return false;
  const now=ts(L.generated),k=m.time.findIndex(t=>ts(t)>now-HR),wi=new Map(w.time.map((t,i)=>[t,i]));if(k<0)return false;const f={t0:m.time[k],hs:[],ws:[],wd:[],band:d.f.band};
  for(let i=k;i<m.time.length&&f.hs.length<169;i++){const j=wi.get(m.time[i]);if(m.wave_height[i]==null||j==null||w.wind_speed_10m[j]==null)break;f.hs.push(m.wave_height[i]*100);f.ws.push(w.wind_speed_10m[j]*10);f.wd.push((w.wind_direction_10m[j]||0)/10)}
  if(f.hs.length<72)return false;d.f=f;
  d.now={gen:L.generated,hs:o.hs,ws:o.ws,wd:o.wd,obsT:o.t,pre:L.warn?.pre||[],active:L.warn?.active||[],ships:L.ships.filter(z=>z.lat>=35.38&&z.lat<=35.535&&z.lon>=129.345&&z.lon<=129.49).map(z=>['',90715.34*z.lon-11742829.2,110952.67*z.lat-3929721.89,z.sog||0,z.hdg==null||z.hdg==511?z.cog||0:z.hdg,z.anch])};auto=true;return true}
function apply(){NOW=ts(d.now.gen);F0=ts(d.f.t0);NF=d.f.hs.length;FE=F0+(NF-1)*HR;
  const y=kst(NOW).getUTCFullYear();preEnd=Math.max(0,...d.now.pre.map(p=>p.day?Date.UTC(p.mon<kst(NOW).getUTCMonth()+1?y+1:y,p.mon-1,p.day,p.h1||24)-9*HR:NOW+12*HR)); // 예비특보: 발효 예상 시각까지
  warnEnd=0;if(d.now.active.length){let i=6;while(i<NF&&(d.f.hs[i]>=300||d.f.ws[i]>=140))i++;warnEnd=F0+i*HR}} // 특보: 예보가 주의보 기준 밑으로 내려갈 때까지
apply();if(await pull())apply();
let cur=NOW,playing=false,col=false;
const mode=t=>t<=PE?'past':Math.abs(t-NOW)<HR*.6?'now':'next';
function sea(t){ // 그 시각의 바다
  if(t<=PE){const i=Math.min(NP-1,Math.max(0,Math.floor((t-P0)/HR)));return{hs:d.hs[i]==null?null:d.hs[i]/100,ws:d.ws[i]==null?null:d.ws[i]/10,wd:d.wd[i]==null?null:d.wd[i]*10,w:+d.wr[i]}}
  if(mode(t)=='now')return{hs:d.now.hs,ws:d.now.ws,wd:d.now.wd,w:d.now.active.length?2:d.now.pre.length?1:0};
  const i=Math.min(NF-1,Math.max(0,Math.round((t-F0)/HR)));return{hs:d.f.hs[i]/100,ws:d.f.ws[i]/10,wd:d.f.wd[i]*10,w:t<warnEnd?2:t<preEnd?1:0}}
function rule(t){ // 앞으로 12시간으로 정하는 다음 자리
  let h=0,w=0,a=0,n=0;const end=t<=PE?PE:FE;for(let k=0;k<12;k++){const u=t+k*HR;if(u>end)break;const s=sea(u);if(s.hs==null){continue}n++;h=Math.max(h,s.hs);w=Math.max(w,s.ws||0);a=Math.max(a,s.w)}
  if(n<9)return{c:-1,h,w,a};return{c:a||h>2.2||w>12?3:h>1.7?2:h>1?1:0,h,w,a}}
const cache=new Map(),ruleH=t=>{const k=Math.floor(t/HR);if(!cache.has(k))cache.set(k,rule(k*HR));return cache.get(k)};
const NAME=['정박지','정박지나 부두','안쪽 부두','다음 창을 기다림','자료 없음'],CL=['#22a9b5','#3b82d6','#2f9e73','#d2483d','#7d8f95'],VC=['','b','c','x','x'];
/* 부두 자리: 같은 좌표의 선석은 나란히 */
const seen={},SP=D.B.map(b=>{const k=b[1]+','+b[2],n=seen[k]=(seen[k]||0)+1;return{n:b[0],x:b[1]/100+(n-1)*1.5-(b[0].includes('환적')?.7:1.6),y:b[2]/100-(n-1)*.9}});
const RING=['B1-1','B1-2','B2-1','B2-2','B3-1','B3-2'].map(n=>D.circ.find(c=>c.n==n)),NB=SP.length;
const spot=(i,j)=>i<6?{x:RING[i].c[0]/100+Math.cos(j*2.4)*RING[i].r/190,y:RING[i].c[1]/100+Math.sin(j*2.4)*RING[i].r/190}:SP[i-6];
const ST=d.st.map((s,j)=>({b:s[0],a:P0+s[1]*HR,e:P0+s[2]*HR,g:s[3],k:s[4],f:s[5],j,...spot(s[0],j%7)})).sort((a,b)=>a.a-b.a);
const len=g=>Math.max(60,Math.min(330,6*Math.cbrt(g||4000)));
const occ=(t,L)=>{const o=new Uint8Array(NB);for(const s of ST){if(s.a>t+L*HR)break;if(s.b>=6&&s.e>t)o[s.b-6]=1}return o};
const findOcc=()=>{const o=new Uint8Array(NB);for(const s of d.now.ships){if(s[3]>.5)continue;let m=2.2,b=-1;SP.forEach((p,i)=>{const r=Math.hypot(p.x-s[1]/100,p.y-s[2]/100);if(r<m&&!o[i]){m=r;b=i}});if(b>=0)o[b]=1}return o};occNow=findOcc();
const rem=(k,h)=>{const r=d.rest[k],i=Math.min(r.length-1,h/6),a=Math.floor(i);return r[a]+(r[Math.min(r.length-1,a+1)]-r[a])*(i-a)};
/* 드나드는 길 */
const path=s=>{const p=[[14,-26]];if(s.b>=6)p.push([-36,10],[-47.9,s.y<30?26:s.y<60?50:54]);if(s.b>=10)p.push([-49.9,81],[-51,104]);p.push([s.x,s.y]);return p};
const along=(p,f)=>{let L=0;const g=[];for(let i=1;i<p.length;i++){const l=Math.hypot(p[i][0]-p[i-1][0],p[i][1]-p[i-1][1]);g.push(l);L+=l}let r=f*L;for(let i=0;i<g.length;i++){if(r<=g[i]||i==g.length-1){const k=Math.min(1,r/g[i]),a=p[i],b=p[i+1];return[a[0]+(b[0]-a[0])*k,a[1]+(b[1]-a[1])*k,Math.atan2(b[1]-a[1],b[0]-a[0])]}r-=g[i]}};
function ships(t){const o=[];
  if(t<=PE){for(const s of ST){if(s.a-1.5*HR>t)break;if(s.e+1.5*HR<t)continue;let x=s.x,y=s.y,a=s.b<6?-(sea(t).wd||0)*Math.PI/180+Math.PI/2:s.b<10?1.2:.35;
      if(t<s.a||t>s.e){const f=t<s.a?1-(s.a-t)/(1.5*HR):1-(t-s.e)/(1.5*HR);[x,y,a]=along(path(s),f);if(t>s.e)a+=Math.PI}o.push({x,y,a,l:len(s.g),k:s.k,o:1})}return o}
  const h=Math.max(0,(t-NOW)/HR);for(const s of d.now.ships){const mv=s[3]>1;let x=s[1]/100,y=s[2]/100,q=1;const a=Math.PI/2-(s[4]||0)*Math.PI/180;
      if(mv){const r=Math.min(h,1.5)*s[3]*18.52;x+=Math.cos(a)*r;y+=Math.sin(a)*r;q=Math.max(0,1-h/1.5)}else q=rem(s[5]?'b':'ts',h);if(q>.04)o.push({x,y,a,l:s[5]||mv?130:115,k:mv?6:5,o:q})}return o}
/* 3D */
const T=THREE,host=$('cv'),R=new T.WebGLRenderer({antialias:true}),S=new T.Scene(),cam=new T.PerspectiveCamera(34,2,1,900);host.prepend(R.domElement);
R.setPixelRatio(Math.min(2,devicePixelRatio));S.background=new T.Color('#bfe0e8');S.fog=new T.Fog('#bfe0e8',190,420);
const hem=new T.HemisphereLight('#ffffff','#48707a',2.1),sun=new T.DirectionalLight('#fff2d8',2.2);sun.position.set(60,90,60);S.add(hem,sun);
const lam=(c,o={})=>new T.MeshLambertMaterial({color:c,...o}),bas=(c,o={})=>new T.MeshBasicMaterial({color:c,...o});
const shp=p=>new T.Shape(p.map(q=>new T.Vector2(q[0]/100,q[1]/100)));
for(const p of D.land){const g=new T.ExtrudeGeometry(shp(p),{depth:.7,bevelEnabled:false});g.rotateX(-Math.PI/2);S.add(new T.Mesh(g,[lam('#dfe3d2'),lam('#9aa79a')]))}
const back=new T.Mesh(new T.BoxGeometry(160,.7,330),lam('#dfe3d2'));back.position.set(-169.5,.35,-60);S.add(back);const nor=new T.Mesh(new T.BoxGeometry(260,.7,170),lam('#dfe3d2'));nor.position.set(-124,.35,-219.8);S.add(nor);
for(const w of D.bw)for(let i=1;i<w.length;i++){const a=w[i-1],b=w[i],dx=(b[0]-a[0])/100,dy=(b[1]-a[1])/100,m=new T.Mesh(new T.BoxGeometry(Math.hypot(dx,dy)+.4,1,.55),lam('#f5f3ea'));m.position.set((a[0]+b[0])/200,.5,-(a[1]+b[1])/200);m.rotation.y=Math.atan2(dy,dx);S.add(m)}
const U={t:{value:0},h:{value:1},c:{value:new T.Color('#1c8b98')},dir:{value:new T.Vector2(1,0)},n:{value:0}};
const sg=new T.PlaneGeometry(420,420,210,210);sg.rotateX(-Math.PI/2);
const wat=new T.Mesh(sg,new T.ShaderMaterial({uniforms:U,vertexShader:`uniform float t,h;uniform vec2 dir;varying float y;varying vec2 q;varying float dd;void main(){vec3 p=position;vec2 g=p.xz;float open=smoothstep(-70.,-10.,p.x);float a=dot(g,dir)*.55-t*1.5,b=dot(g,vec2(dir.y,-dir.x)*.4+dir*.5)*.9-t*1.9,c=dot(g,dir*1.7+vec2(.3))-t*2.6;y=(sin(a)*.55+sin(b)*.3+sin(c)*.18)*(.25+.75*open);p.y=-.55+y*h*.34;q=g;vec4 m=modelViewMatrix*vec4(p,1.);dd=-m.z;gl_Position=projectionMatrix*m;}`,
 fragmentShader:`uniform vec3 c;uniform float h,n;varying float y;varying vec2 q;varying float dd;void main(){vec3 k=c*(1.+y*.22*min(h,3.));float f=smoothstep(.62,.95,y)*smoothstep(1.1,2.6,h);k=mix(k,vec3(.95),f*.75);k*=1.-n*.5;k=mix(k,mix(vec3(.75,.88,.91),vec3(.05,.12,.17),n),smoothstep(190.,400.,dd));gl_FragColor=vec4(k,1.);
 #include <colorspace_fragment>
 }`}));S.add(wat);
const rings=RING.map(c=>{const m=new T.Mesh(new T.RingGeometry(c.r/100-.35,c.r/100,48),bas('#ffffff',{transparent:true,opacity:.95}));m.rotation.x=-Math.PI/2;m.position.set(c.c[0]/100,.5,-c.c[1]/100);S.add(m);const f=new T.Mesh(new T.CircleGeometry(c.r/100-.35,48),bas('#22a9b5',{transparent:true,opacity:.35,depthWrite:false}));f.rotation.x=-Math.PI/2;f.position.copy(m.position).setY(.48);S.add(f);return f});
const pads=SP.map((p,i)=>{const m=new T.Mesh(new T.BoxGeometry(i<4?1.2:1.2,.5,i<4?1.9:.75),bas('#fff'));m.position.set(p.x,1.1,-p.y);S.add(m);return m});
const hull=(()=>{const s=new T.Shape([[-.5,-.08],[.3,-.08],[.5,0],[.3,.08],[-.5,.08]].map(q=>new T.Vector2(...q)));const g=new T.ExtrudeGeometry(s,{depth:.07,bevelEnabled:false});g.rotateX(-Math.PI/2);return g})(),cab=new T.BoxGeometry(.1,.1,.13);cab.translate(-.38,.11,0);
const KC=['#7a6a58','#d9572b','#2f6fbf','#8d4fb0','#5a5148','#38525c','#e08a1e'],KN=['기타','기름·가스','컨테이너','자동차','벌크'];
const pool=[...Array(260)].map(()=>{const g=new T.Group(),a=new T.Mesh(hull,lam('#333',{transparent:true})),b=new T.Mesh(cab,lam('#fff',{transparent:true}));g.add(a,b);g.visible=false;S.add(g);return{g,a,b}});
/* 시간 기둥: 위로 갈수록 나중. 1시간 = VK */
const VK=.3,colG=new T.Group();S.add(colG);const unit=new T.BoxGeometry(1,1,1);unit.translate(0,.5,0);let colKey='';
const WX=20,WY=92; // 파고 기둥 자리
function columns(){const k=col?Math.floor(cur/HR)+'':'';if(k==colKey)return;colKey=k;for(const c of colG.children)c.material.dispose();colG.clear();if(!col)return;
  const add=(x,y,a,b,w,c,o)=>{const m=new T.Mesh(unit,lam(c,{transparent:true,opacity:o,depthWrite:o>.7}));m.position.set(x,1.6+a*VK,-y);m.scale.set(w,(b-a)*VK,w);colG.add(m)};
  if(cur<=PE)for(const s of ST){if(s.a>cur+72*HR)break;if(s.e<=cur)continue;add(s.x,s.y,Math.max(0,(s.a-cur)/HR),Math.min(72,(s.e-cur)/HR),s.b<6?.9:.7,KC[s.k],.82)}
  else{const h=Math.max(0,(cur-NOW)/HR);d.now.ships.forEach(s=>{if(s[3]>1)return;const q=s[5]?'b':'ts',near=SP.some((p,i)=>Math.hypot(p.x-s[1]/100,p.y-s[2]/100)<2.2);if(!s[5]&&!near)return;for(let i=0;i<72;i+=12){const o=rem(q,h+i+6);if(o>.06)add(s[1]/100,s[2]/100,i,i+12,.8,'#123a48',.12+o*.8)}})}
  for(let i=0;i<72;i+=3){const u=cur+i*HR;if((cur<=PE&&u>PE)||u>FE)break;const s=sea(u);if(s.hs!=null)add(WX,WY,i,i+3,Math.max(.6,s.hs*2.4),CL[ruleH(u).c<0?4:ruleH(u).c],1)}}
const tags=[['벙커링전용정박지',-14,24,1],['남방파제 환적부두',-62.5,23,1],['북방파제 환적부두',-56.9,47.4,1],['본항 안쪽 부두',-60,108,1]].map(a=>{const e=document.createElement('span');e.className='tag';e.textContent=a[0];host.append(e);return{e,p:new T.Vector3(a[1],3,-a[2])}});
const tw=document.createElement('span');tw.className='tag w';tw.textContent='외해 파고, 위로 72시간';host.append(tw);tags.push({e:tw,p:new T.Vector3(WX,1.6+72*VK+3,-WY),c:1});
let az=.62,el=.74,zoom=1;function pose(){const r=(host.clientWidth/host.clientHeight<1.25?172:col?138:122)/zoom,c=new T.Vector3(-33+(col?6:0),col?7:0,col?-64:-62);cam.position.set(c.x+Math.sin(az)*Math.cos(el)*r,Math.sin(el)*r,c.z+Math.cos(az)*Math.cos(el)*r);cam.lookAt(c)}
const v3=new T.Vector3();
function paint(dt){const s=sea(cur),h=s.hs??1,H=kst(cur).getUTCHours()+kst(cur).getUTCMinutes()/60,night=Math.max(0,Math.min(1,H<6.5?1:H<8?(8-H)/1.5:H<16.8?0:H<18.3?(H-16.8)/1.5:1));
  U.t.value+=dt;U.h.value+=(h-U.h.value)*.2;U.n.value=night;U.dir.value.set(Math.cos((s.wd||0)*Math.PI/180+Math.PI/2),Math.sin((s.wd||0)*Math.PI/180+Math.PI/2));
  const bg=new T.Color('#bfe0e8').lerp(new T.Color('#0d2530'),night);S.background.copy(bg);S.fog.color.copy(bg);hem.intensity=2.1-night*1.25;sun.intensity=2.2-night*1.9;
  const L=ships(cur);pool.forEach((p,i)=>{const z=L[i];p.g.visible=!!z;if(!z)return;p.g.position.set(z.x,.25+Math.sin(U.t.value*1.3+i)*.05*h,-z.y);p.g.rotation.y=z.a;const l=z.l/100*(innerWidth<760?3.4:2.7);p.g.scale.setScalar(l);p.a.material.color.set(KC[z.k]);p.a.material.opacity=p.b.material.opacity=z.o});
  columns();pose();R.render(S,cam);const W=host.clientWidth,Q=host.clientHeight,bx=innerWidth>760?document.querySelector('.box').offsetWidth+document.querySelector('.box').offsetLeft+6:0,bh=document.querySelector('.box').offsetHeight+18;
  for(const g of tags){v3.copy(g.p).project(cam);let x=(v3.x+1)/2*W-g.e.offsetWidth/2,y=(1-v3.y)/2*Q-24;if(bx&&y<bh&&x<bx)x=bx;x=Math.max(4,Math.min(W-g.e.offsetWidth-4,x));g.e.style.transform=`translate(${Math.round(x)}px,${Math.round(Math.max(4,y))}px)`;g.e.hidden=!!g.c&&!col}}
/* 글자 */
const RT=[[6.09,5.58,4.91,2.67],[5.34,6.18,4.93,4.93],[4.36,4.88,4.48,3.46],[3.03,3.53,2.3,1.4],[2.82,3.84,1.36,.93]];
const usual=s=>s.hs==null||s.ws==null?null:s.hs>2.5?0:RT[s.hs<=.5?0:s.hs<=1?1:s.hs<=1.5?2:s.hs<=2?3:4][s.ws<=3?0:s.ws<=5?1:s.ws<=8?2:3];
let last='';
function text(){const key=Math.floor(cur/HR)+'';if(key==last)return;last=key;const m=mode(cur),s=sea(cur),r=ruleH(cur),c=r.c<0?4:r.c;
  $('wd').textContent=m=='past'?`${dayS(cur)} ${hm(cur)}`:m=='now'?`${mdh(NOW)} ${kst(NOW).getUTCMinutes()}분`:mdh(cur);$('wm').textContent=m=='past'?'실제 기록':m=='now'?Date.now()-NOW>18e5?`${Math.round((Date.now()-NOW)/6e4)<120?Math.round((Date.now()-NOW)/6e4)+'분':Math.round((Date.now()-NOW)/HR)+'시간'} 전에 받은 자료`:'실시간 자료':`예보, ${Math.max(1,Math.round((cur-NOW)/HR))}시간 뒤`;
  $('v').className='v '+VC[c];$('v1').textContent=NAME[c];
  let why=c==4?'12시간을 볼 자료가 모자랍니다.':r.a?(r.a==2?'풍랑 특보 중입니다.':'풍랑 예비특보가 있습니다.'):r.w>12?`12시간 안에 바람이 ${r.w.toFixed(1)}m/s까지 붑니다.`:`12시간 안의 최고 파고 ${r.h.toFixed(1)}m`;
  if(c==3){const end=cur<=PE?PE:FE;let u=0;for(let k=1;k<=168;k++){const t=(Math.floor(cur/HR)+k)*HR;if(t+11*HR>end)break;const q=ruleH(t);if(q.c>=0&&q.c<3){u=t;break}}why+=u?` 다음 창은 ${mdh(u)}, ${NAME[ruleH(u).c]}입니다.`:' 7일 안에 다음 창이 보이지 않습니다.'}$('v2').textContent=why;
  const o=m=='past'?occ(cur,12):occNow,fr=(a,b)=>{let n=0;for(let i=a;i<b;i++)n+=!o[i];return n},u=usual(s),L=ships(cur);
  const row=[['외해 파고',s.hs==null?'없음':s.hs.toFixed(1)+'m'],['외해 풍속',s.ws==null?'없음':s.ws.toFixed(1)+'m/s'],['이런 바다에 온 배',u==null?'없음':u?`하루 ${u.toFixed(1)}척`:'거의 없음']];
  if(m=='past')row.push(['12시간 빈 부두',`방파제 ${fr(0,4)} · 안쪽 ${fr(4,22)}`]);else if(m=='now')row.push(['배가 없는 부두(추정)',`방파제 ${fr(0,4)} · 안쪽 ${fr(4,22)}`]);else row.push(['부두 빈자리','예보로 알 수 없음']);
  $('k').innerHTML=row.map(q=>`<dt>${q[0]}</dt><dd>${q[1]}</dd>`).join('');
  const okA=c==0||c==1,okT=c==1,okI=c==1||c==2;rings.forEach(f=>{f.material.color.set(okA?'#22d3c5':'#c9382c');f.material.opacity=okA?.5:.72});pads.forEach((p,i)=>{const ok=i<4?okT:okI;p.material.color.set(m=='next'?(ok?'#9ad7bd':'#9aa7ab'):o[i]?'#5b6b70':ok?'#12d18e':'#f4f6f5')});
  $('leg').innerHTML=(m=='past'?[1,2,3,4,0].map(i=>[KC[i],KN[i]]):[[KC[5],'멈춘 배'],...(m=='now'?[[KC[6],'움직이는 배']]:[])]).concat(m=='next'?[['#9ad7bd','날씨가 맞는 부두']]:[['#12d18e','쓸 수 있는 빈 부두'],['#5b6b70','찬 부두']]).map(q=>`<span><i style="background:${q[0]}"></i>${q[1]}</span>`).join('');
  document.querySelectorAll('[data-go]').forEach(b=>b.setAttribute('aria-pressed',b.dataset.go==m));$('day').value=iso(cur);$('c1').textContent=m=='past'?'외해 파고(실측)와 다음 자리. 끌어서 시간을 옮깁니다.':'외해 파고(예보, 흐린 띠는 과거 예보 오차 10~90%)와 다음 자리. 끌어서 시간을 옮깁니다.';draw();over()}
/* 시간축 */
const fit=c=>{const w=c.clientWidth,h=+c.getAttribute('data-h')||c.height;c.setAttribute('data-h',h);const r=Math.min(2,devicePixelRatio);if(c.width!=Math.round(w*r)){c.width=w*r;c.height=h*r;c.style.height=h+'px'}const g=c.getContext('2d');g.setTransform(r,0,0,r,0,0);g.clearRect(0,0,w,h);g.font='13px "IBM Plex Sans KR",sans-serif';return[g,w,h]};
let win=[0,1],hold=false;function span(){if(cur<=PE){if(hold&&cur>=win[0]&&cur<=win[1])return win;const n=innerWidth<760?6:14;let a=cur-n*12*HR;a=Math.max(P0,Math.min(PE-n*24*HR,a));return win=[a,a+n*24*HR]}return win=[F0,FE]}
function draw(){const[g,w,H]=fit($('tl')),[a,b]=span(),X=t=>(t-a)/(b-a)*w,bot=H-34,Y=h=>bot-h/4.5*(bot-8);g.fillStyle='#04303c';g.fillRect(0,0,w,H);
  for(let t=Math.ceil(a/HR)*HR;t<b;t+=HR){const r=ruleH(t);g.fillStyle=CL[r.c<0?4:r.c];g.fillRect(X(t),bot,(HR/(b-a))*w+.6,10)}
  g.strokeStyle='#ffffff2e';g.fillStyle='#b9d6da';const step=w<600?2:1;let n=0;for(let t=Math.ceil((a+9*HR)/864e5)*864e5-9*HR;t<b;t+=864e5){g.beginPath();g.moveTo(X(t),0);g.lineTo(X(t),bot);g.stroke();if(n++%step==0&&X(t)<w-34){const k=kst(t);g.fillText(`${k.getUTCMonth()+1}/${k.getUTCDate()}`,X(t)+3,H-6)}}
  if(b>PE){g.fillStyle='#ffffff30';g.beginPath();const q=[];for(let i=0;i<NF;i++){const dd=Math.floor(i/24);if(dd>3)break;const h=d.f.hs[i]/100,z=d.f.band[dd];q.push([X(F0+i*HR),Y(Math.max(0,h+z[0])),Y(h+z[1])])}q.forEach((p,i)=>i?g.lineTo(p[0],p[2]):g.moveTo(p[0],p[2]));q.reverse().forEach(p=>g.lineTo(p[0],p[1]));g.fill();const x4=X(F0+96*HR);if(x4<w-150){g.fillStyle='#b9d6da';g.fillText('여기부터 오차를 재지 않음',x4+6,40)}}
  g.setLineDash([4,4]);for(const l of[1,1.7,2.2]){g.strokeStyle='#ffffff66';g.beginPath();g.moveTo(0,Y(l));g.lineTo(w,Y(l));g.stroke();g.fillStyle='#eaf5f5';g.fillText(l.toFixed(1)+'m',l==1.7?42:4,Y(l)-3)}g.setLineDash([]);
  g.strokeStyle='#fff';g.lineWidth=2;g.beginPath();let up=true;for(let t=Math.ceil(a/HR)*HR;t<=b;t+=HR){const h=t<=PE?sea(t).hs:d.f.hs[Math.round((t-F0)/HR)]/100;if(h==null||isNaN(h)){up=true;continue}up?g.moveTo(X(t),Y(h)):g.lineTo(X(t),Y(h));up=false}g.stroke();g.lineWidth=1;
  const x=X(Math.max(a,cur));g.fillStyle='#ffc21f';g.fillRect(x-1.5,0,3,bot+10);g.beginPath();g.arc(x,7,7,0,7);g.fill()}
const dm=[];for(let i=0;i<NP;i+=24){let m=0;for(let k=i;k<i+24&&k<NP;k++)m=Math.max(m,d.hs[k]||0);dm.push(m/100)}
function over(){const[g,w,H]=fit($('ov')),X=t=>(t-P0)/(FE-P0)*w,bot=H-18;g.fillStyle='#04303c';g.fillRect(0,0,w,H);dm.forEach((m,i)=>{g.fillStyle=m>2.2?'#d2483d':m>1.7?'#2f9e73':m>1?'#3b82d6':'#22a9b5';const y=m/6*bot;g.fillRect(X(P0+i*864e5),bot-y,Math.max(1,w/dm.length),y)});g.fillStyle='#ffffff1c';g.fillRect(X(PE),0,X(F0)-X(PE),bot);g.fillStyle='#fff';g.fillRect(X(F0),0,Math.max(3,X(FE)-X(F0)),bot);
  g.fillStyle='#b9d6da';for(const[y,m]of[[2025,1],[2025,7],[2026,1],[2026,7]])g.fillText(`${y}년 ${m}월`,X(Date.UTC(y,m-1,1))+2,H-4);g.textAlign='right';g.fillText(w<600?'예보':'12월은 기록 없음, 흰 띠는 예보',w-2,H-4);g.textAlign='left';g.fillStyle='#ffc21f';g.fillRect(X(cur)-1.5,0,3,bot)}
function go(t,k){t=Math.max(P0,Math.min(FE,t));if(t>PE&&t<F0)t=t-PE<F0-t&&k!='day'?PE:NOW;if(t>PE&&t<NOW)t=NOW;cur=t;text();if(still&&!playing)paint(0)}
const stop=()=>{playing=false;$('play').textContent='재생'};
$('play').onclick=()=>{if(playing)return stop();if(cur>=FE-HR)go(NOW);playing=true;$('play').textContent='멈춤';kick()};
document.querySelectorAll('[data-go]').forEach(b=>b.onclick=()=>{hold=false;const k=b.dataset.go;if(k=='past'){stop();go(ts('2026-03-01T00'))}else if(k=='now'){stop();go(NOW)}else{go(NOW+HR);if(!playing&&!still)$('play').click()}});
document.querySelectorAll('[data-t]').forEach(b=>b.onclick=()=>{hold=false;go(ts(b.dataset.t));if(!playing&&!still)$('play').click()});
$('day').min=iso(P0);$('day').onchange=e=>{if(e.target.value){hold=false;stop();go(ts(e.target.value+'T12'),'day')}};
$('col').onclick=()=>{col=!col;$('col').setAttribute('aria-pressed',col);$('col').textContent=col?'시간 기둥 내리기':'시간 기둥 세우기';el=col?.44:.74;if(still)paint(0)};
const drag=(c,f)=>{let on=false;c.onpointerdown=e=>{on=true;c.setPointerCapture(e.pointerId);stop();f(e.offsetX/c.clientWidth,1)};c.onpointermove=e=>on&&f(e.offsetX/c.clientWidth,0);c.onpointerup=c.onpointercancel=()=>{on=false;hold=false;draw()}};
drag($('tl'),(x)=>{hold=true;go(win[0]+Math.max(0,Math.min(1,x))*(win[1]-win[0]))});drag($('ov'),x=>{hold=false;go(P0+Math.max(0,Math.min(1,x))*(FE-P0))});
$('tl').onkeydown=e=>{const k={ArrowLeft:-1,ArrowRight:1,PageUp:-24,PageDown:24}[e.key];if(k){e.preventDefault();go(cur+k*HR)}};
let px,py,dn=false;host.onpointerdown=e=>{dn=true;px=e.clientX;py=e.clientY};addEventListener('pointerup',()=>dn=false);addEventListener('pointercancel',()=>dn=false);addEventListener('pointermove',e=>{if(!dn)return;az=Math.max(-.5,Math.min(1.7,az-(e.clientX-px)*.005));if(e.pointerType=='mouse')el=Math.max(.2,Math.min(1.35,el+(e.clientY-py)*.004));px=e.clientX;py=e.clientY;if(still)paint(0)});
let lastF=0,raf=0,vis=true;const kick=()=>{if(!raf&&vis&&!document.hidden){lastF=performance.now();raf=requestAnimationFrame(loop)}};
function loop(n){raf=0;const dt=Math.min(.06,(n-lastF)/1000||.016);lastF=n;if(playing){let t=cur+dt*5*HR;if(cur<=PE&&t>PE){t=PE;stop()}if(t>=FE){t=FE;stop()}hold=t<win[1]-6*HR;cur=t;text()}paint(dt);if((!still||playing)&&vis&&!document.hidden)raf=requestAnimationFrame(loop)}
const io=new IntersectionObserver(e=>{vis=e[0].isIntersecting;vis&&kick()});io.observe($('stage'));document.addEventListener('visibilitychange',kick);
const rs=()=>{const w=host.clientWidth,h=host.clientHeight;R.setSize(w,h);cam.aspect=w/h;cam.updateProjectionMatrix();draw();over();paint(0)};
const gen=()=>{$('day').max=iso(FE);$('gen').textContent=`${dayS(NOW)} ${kst(NOW).getUTCHours()}시 ${z2(kst(NOW).getUTCMinutes())}분`;$('auto').textContent=auto?'화면을 켜 두면 5분마다 새로 받습니다.':'지금은 새 자료를 받지 못해 이 시각에 멈춰 있습니다.'};gen();
async function refresh(){if(document.hidden)return;const m=mode(cur);if(!await pull())return;apply();cache.clear();occNow=findOcc();colKey='';if(m=='now')cur=NOW;else if(m=='next')cur=Math.max(NOW,Math.min(FE,cur));last='';gen();text();if(still)paint(0)}
if(location.protocol!='file:')setInterval(refresh,3e5);
text();const ro=new ResizeObserver(rs);ro.observe(host);rs();kick();
window.claude?.hot?.snapshot(()=>({t:cur,col}));window.claude?.hot?.ready?.(s=>{if(s?.t)go(s.t);if(s?.col&&!col)$('col').click()});
window.P4={go:(s)=>{stop();go(ts(s))},st:()=>({auto,cur,NOW,FE,sh:d.now.ships.length,txt:$('v1').textContent+' / '+$('v2').textContent,k:$('k').innerText,n:ships(cur).length}),refresh,occ,ruleH,ts};
})();
