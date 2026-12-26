/* 하늘과 바다. 값은 모두 바깥에서 받는다: 해·달 위치, 구름양, 파고·주기·파향, 항내 바람. */
import * as T from './lib/three.module.min.js';
export const SKY=`
uniform vec3 uSun,uMoon,uZen,uHor,uGlow,uSunC;uniform float uCloud,uNight,uCt,uMoonP;
float h21(vec2 p){p=fract(p*vec2(123.34,456.21));p+=dot(p,p+45.32);return fract(p.x*p.y);}
float vn(vec2 p){vec2 i=floor(p),f=fract(p);f=f*f*(3.-2.*f);return mix(mix(h21(i),h21(i+vec2(1,0)),f.x),mix(h21(i+vec2(0,1)),h21(i+vec2(1,1)),f.x),f.y);}
float fbm(vec2 p){float a=.5,s=0.;mat2 m=mat2(1.6,1.2,-1.2,1.6);for(int i=0;i<5;i++){s+=a*vn(p);p=m*p+7.3;a*=.5;}return s;}
vec3 skyBase(vec3 d){float y=max(d.y,0.);vec3 c=mix(uHor,uZen,pow(y,.50));float mu=max(dot(d,uSun),0.);
 c+=uGlow*(.55*pow(mu,5.)*exp(-y*5.)+.30*pow(mu,40.)+.8*pow(mu,420.));
 float g=dot(uHor,vec3(.3,.55,.15));vec3 o=vec3(.92,.97,1.04)*g*(.62+.32*(1.-exp(-y*3.)));return mix(c,o,smoothstep(.35,1.,uCloud)*.93);}
vec4 clouds(vec3 d){if(d.y<.012)return vec4(0);vec2 p=d.xz/(d.y+.09)*1.15+uCt;float n=fbm(p*.9),c=clamp(uCloud,0.,1.);if(c<.03)return vec4(0);
 float th=mix(.78,.18,c),a=smoothstep(th,th+.26,n+.10*(fbm(p*3.1)-.5));vec2 s=normalize(uSun.xz+1e-4)*.22;float q=smoothstep(th-.05,th+.5,fbm((p+s)*.9));
 float mu=max(dot(d,uSun),0.);float hb=dot(uHor,vec3(.3,.55,.15));vec3 lit=uSunC*(.16+.35*pow(mu,12.))*(1.-.8*q)*mix(1.,.10,smoothstep(.75,1.,c))+uHor*.62*(1.-.35*q)+hb*.10;
 lit=mix(lit,vec3(.9,.96,1.05)*hb*(.92-.55*q),smoothstep(.72,1.,c));return vec4(lit,a*smoothstep(.012,.13,d.y)*.97);}
vec3 skyFull(vec3 d,float hi){vec3 c=skyBase(d);
 if(uNight>.02){float m=max(dot(d,uMoon),0.);c+=uNight*(1.-uCloud*.8)*uMoonP*(vec3(.62,.7,.85)*.035*pow(m,30.)+vec3(1.,.97,.9)*2.2*smoothstep(.99994,.99997,m)*hi);
  if(hi>.5){vec3 q=floor(d*330.);float s=h21(q.xy+q.z*17.);c+=uNight*uNight*(1.-uCloud)*vec3(.8,.88,1.)*step(.9975,s)*(s-.9975)*160.*smoothstep(.02,.3,d.y);}}
 if(hi>.5)c+=uSunC*14.*smoothstep(.99996,.999985,dot(d,uSun))*(1.-smoothstep(.5,.95,uCloud));
 vec4 k=clouds(d);return mix(c,k.rgb,k.a);}
`;
export const NW=10;
export const WAVE=`
#define NW ${NW}
uniform vec4 uW[NW],uV[NW];uniform sampler2D uExpo;uniform vec4 uBox;uniform vec3 uDir;uniform float uTide;
float ex1(vec2 u,float i){vec2 c=vec2(mod(i,4.),floor(i/4.+.01));vec2 q=(c+u)*vec2(.25,.5);return texture2D(uExpo,vec2(q.x,q.y)).r;}
float expo(vec2 p){vec2 u=clamp((p-uBox.xy)/(uBox.zw-uBox.xy),vec2(.004),vec2(.996));return mix(ex1(u,uDir.x),ex1(u,uDir.y),uDir.z);}
`;
/* uW: 방향x, 방향z, 파수, 바깥 진폭 / uV: 위상, 뾰족함, 항내 잔파도 진폭, 파장 */
export function makeEnv(R,A,q){
const S=new T.Scene();const U={uSun:{value:new T.Vector3(0,1,0)},uMoon:{value:new T.Vector3(0,1,0)},uZen:{value:new T.Color()},uHor:{value:new T.Color()},uGlow:{value:new T.Color()},uSunC:{value:new T.Color()},uCloud:{value:0},uNight:{value:0},uCt:{value:0},uMoonP:{value:1},uFog:{value:1e-4}};
const dome=new T.Mesh(new T.SphereGeometry(1,48,24),new T.ShaderMaterial({uniforms:U,side:T.BackSide,depthWrite:false,depthTest:false,vertexShader:`varying vec3 vD;void main(){vD=position;gl_Position=projectionMatrix*vec4(mat3(viewMatrix)*position,1.);gl_Position.z=gl_Position.w*.99999;}`,fragmentShader:SKY+`varying vec3 vD;void main(){vec3 d=normalize(vD);gl_FragColor=vec4(skyFull(vec3(d.x,max(d.y,0.),d.z),1.),1.);
#include <tonemapping_fragment>
#include <colorspace_fragment>
}`}));dome.frustumCulled=false;dome.renderOrder=-10;
/* 물에 비칠 하늘: 작은 파노라마로 미리 그린다 */
const rt=new T.WebGLRenderTarget(512,256,{type:T.HalfFloatType,generateMipmaps:true,minFilter:T.LinearMipmapLinearFilter,magFilter:T.LinearFilter,wrapS:T.RepeatWrapping,depthBuffer:false});
const qs=new T.Scene(),qc=new T.OrthographicCamera(-1,1,1,-1,0,1);qs.add(new T.Mesh(new T.PlaneGeometry(2,2),new T.ShaderMaterial({uniforms:U,depthTest:false,depthWrite:false,vertexShader:`varying vec2 u;void main(){u=uv;gl_Position=vec4(position.xy,0.,1.);}`,fragmentShader:SKY+`varying vec2 u;void main(){float a=(u.x-.5)*6.2831853,e=(u.y-.5)*3.14159265;vec3 d=vec3(cos(e)*sin(a),sin(e),-cos(e)*cos(a));gl_FragColor=vec4(skyFull(vec3(d.x,abs(d.y)+.004,d.z),0.),1.);}`})));
/* 잔물결 무늬: 주기적으로 이어지는 기울기 지도 */
const N=256,buf=new Uint8Array(N*N*4),gx=new Float32Array(N*N),gz=new Float32Array(N*N),hh=new Float32Array(N*N);let sd=5;const rnd=()=>{sd=(sd*16807)%2147483647;return sd/2147483647};
for(let i=0;i<84;i++){const k=5+Math.pow(rnd(),1.25)*34,a=(rnd()-.5)*3.4,kx=Math.round(k*Math.cos(a)),kz=Math.round(k*Math.sin(a)),K=Math.hypot(kx,kz)||1,am=Math.pow(K,-1.08),ph=rnd()*6.283,w=6.2831853/N;for(let y=0;y<N;y++)for(let x=0;x<N;x++){const t=(kx*x+kz*y)*w+ph,c=Math.cos(t)*am;gx[y*N+x]+=c*kx;gz[y*N+x]+=c*kz;hh[y*N+x]+=Math.sin(t)*am}}
let v=0;for(let i=0;i<N*N;i++)v+=gx[i]**2+gz[i]**2;v=Math.sqrt(v/N/N);for(let i=0;i<N*N;i++){buf[i*4]=T.MathUtils.clamp(128+gx[i]/v*46,0,255);buf[i*4+1]=T.MathUtils.clamp(128+gz[i]/v*46,0,255);buf[i*4+2]=T.MathUtils.clamp(128+hh[i]*210,0,255);buf[i*4+3]=255}
const rip=new T.DataTexture(buf,N,N);rip.wrapS=rip.wrapT=T.RepeatWrapping;rip.magFilter=T.LinearFilter;rip.minFilter=T.LinearMipmapLinearFilter;rip.generateMipmaps=true;rip.anisotropy=q.aniso;rip.needsUpdate=true;
const W={uW:{value:[...Array(NW)].map(()=>new T.Vector4(1,0,.1,0))},uV:{value:[...Array(NW)].map(()=>new T.Vector4(0,0,0,60))},uExpo:{value:A.expo},uBox:{value:new T.Vector4(...A.box)},uDir:{value:new T.Vector3(0,1,0)},uTide:{value:0}};
const WU={...U,...W,uEnv:{value:rt.texture},uRip:{value:rip},uT:{value:0},uSdf:{value:A.sdf},uFar:{value:A.farSdf},uFBox:{value:new T.Vector4(...A.farBox)},uWind:{value:new T.Vector4(1,0,5,5)},uHs:{value:new T.Vector2(1,.2)},uFoam:{value:2},uAmb:{value:new T.Color()},uK:{value:1},uGlowT:{value:A.glow},uC:{value:new T.Vector3()}};
/* 물 표면: 눈 아래가 촘촘하고 멀수록 성긴 동심원 그물 */
const nr=q.low?170:250,na=q.low?220:340,pos=new Float32Array((nr+1)*(na+1)*3),idx=[];for(let j=0;j<=nr;j++){const r=j?1.6*Math.pow(42000/1.6,(j-1)/(nr-1)):0;for(let i=0;i<=na;i++){const a=i/na*6.2831853,k=(j*(na+1)+i)*3;pos[k]=Math.cos(a)*r;pos[k+1]=r*Math.max(Math.pow(42000/1.6,1/(nr-1))-1,6.283/na);pos[k+2]=Math.sin(a)*r;if(j<nr&&i<na){const p=j*(na+1)+i;idx.push(p,p+1,p+na+1,p+1,p+na+2,p+na+1)}}}
const g=new T.BufferGeometry();g.setAttribute('position',new T.BufferAttribute(pos,3));g.setIndex(idx);
const mat=new T.ShaderMaterial({uniforms:WU,side:T.DoubleSide,vertexShader:WAVE+`uniform vec3 uC;varying vec3 vP;varying vec2 vO;varying float vE;
void main(){vec2 p=position.xz+uC.xz;float s=position.y+.02,e=expo(p);vec3 o=vec3(p.x,uTide,p.y);for(int i=0;i<NW;i++){float A=uW[i].w*e+uV[i].z,w=clamp((uV[i].w/s-2.)*.4,0.,1.);if(w>0.){float f=uW[i].z*dot(uW[i].xy,p)-uV[i].x;o.y+=A*w*sin(f);o.xz+=uW[i].xy*(A*w*uV[i].y*cos(f));}}
vO=p;vP=o;vE=e;gl_Position=projectionMatrix*viewMatrix*vec4(o,1.);}`,
fragmentShader:SKY+WAVE+`uniform sampler2D uEnv,uRip,uSdf,uFar,uGlowT;uniform vec4 uFBox,uWind;uniform vec2 uHs;uniform float uT,uFoam,uFog,uK;uniform vec3 uAmb;varying vec3 vP;varying vec2 vO;varying float vE;
vec3 env(vec3 d,float l){vec2 u=vec2(atan(d.x,-d.z)/6.2831853+.5,asin(clamp(d.y,-1.,1.))/3.14159265+.5);return textureLod(uEnv,u,l).rgb;}
void main(){vec3 V=cameraPosition-vP;float D=length(V);V/=D;vec2 p=vO;float fp=max(length(dFdx(p)),length(dFdy(p)))*.8+.001,e=expo(p);
 float sd=(texture2D(uSdf,clamp((p-uBox.xy)/(uBox.zw-uBox.xy),0.,1.)).r-.50196)*200.79;vec2 fu=(p-uFBox.xy)/(uFBox.zw-uFBox.xy);float fs=(texture2D(uFar,clamp(fu,0.,1.)).r-.50196)*803.;
 bool inb=p.x>uBox.x&&p.x<uBox.z&&p.y>uBox.y&&p.y<uBox.w;if(!inb)sd=fs;
 vec2 gr=vec2(0);float h=0.,lost=0.,sig=0.,hb=0.,sb=0.;for(int i=0;i<NW;i++){float A=uW[i].w*e+uV[i].z,k=uW[i].z,w=clamp((uV[i].w/fp-1.6)*.35,0.,1.),f=k*dot(uW[i].xy,p)-uV[i].x;gr+=uW[i].xy*(k*A*w*cos(f));h+=A*w*sin(f);sig+=A*A*.5;if(i>1&&i<7){hb+=k*A*w*sin(f);sb+=k*k*A*A*.5;}lost+=.5*k*k*A*A*(1.-w*w);}
 float U=mix(uWind.w,uWind.z,smoothstep(.12,.75,e)),mss=.0024+.0040*U;vec2 wd=uWind.xy;mat2 M=mat2(wd.x,wd.y,-wd.y,wd.x);
 vec2 pw=p*M;mat2 r2=mat2(.819,.574,-.574,.819),r3=mat2(.342,-.940,.940,.342);float gust=.62+.76*vn(p/410.+uT*.012)*(.55+.9*vn(p/1370.-uT*.004));
 vec2 a1=(texture2D(uRip,pw/11.3+vec2(-uT*.075,uT*.011)).rg-.50196),a2=r2*(texture2D(uRip,(pw*r2)/37.7+vec2(-uT*.040,uT*.012)).rg-.50196),a3=r3*(texture2D(uRip,(pw*r3)/129.+vec2(uT*.006,uT*.014)).rg-.50196);
 mss*=gust;float rs=sqrt(mss)*2.0;vec2 rp=(a1*.60+a2*.80+a3*.45)*rs;gr+=M*rp;float ro=clamp(lost+mss*(.25+.75*smoothstep(.05,3.,fp)),.0015,.09);
 vec3 N=normalize(vec3(-gr.x,1.,-gr.y));float nv=max(dot(N,V),.02);if(dot(N,V)<0.)N=normalize(N-V*dot(N,V)*1.02);
 float sr=sqrt(ro);float F=.02+.98*pow(1.-nv,5.*exp(-2.69*sr))/(1.+22.7*pow(sr,1.5));
 vec3 Rr=reflect(-V,N);Rr.y=abs(Rr.y)+.01;Rr=normalize(Rr);vec3 refl=env(Rr,clamp(sr*17.,0.,6.));
 /* 햇빛·달빛 반짝임 */
 vec3 sp=vec3(0);for(int j=0;j<2;j++){vec3 L=j==0?uSun:uMoon;if(L.y<-.01)continue;vec3 H=normalize(L+V);float nh=max(dot(N,H),1e-3),t2=(1.-nh*nh)/(nh*nh),r=ro+(j==0?.0006:.002),Dg=exp(-t2/(2.*r))/(6.2832*r*nh*nh*nh*nh),Fg=.02+.98*pow(1.-max(dot(H,V),0.),5.);float q=min(Dg*Fg/(4.*max(nv,.14)*max(L.y,.10)+.02)*max(L.y,.03),70.);sp+=(j==0?uSunC*(1.-smoothstep(.45,.97,uCloud)):vec3(.030,.034,.042)*uNight*uMoonP*(1.-uCloud*.85))*q;}
 /* 물빛: 항 안은 탁한 청록, 먼바다는 짙은 남색 */
 float of=smoothstep(150.,3400.,-max(sd,fs));vec3 bc=mix(vec3(.013,.060,.058),vec3(.0045,.026,.046),of);float hn=h/(sqrt(sig)*2.+.06);
 vec3 ir=uAmb+uSunC*max(uSun.y,0.)*.34*(1.-.85*smoothstep(.4,1.,uCloud));vec3 body=bc*ir*(1.05+.30*hn*min(uHs.x*e,3.)*.4);
 float back=pow(max(dot(V,-normalize(vec3(uSun.x,-.12,uSun.z))),0.),3.);body+=vec3(.010,.075,.062)*ir*max(h,0.)*.32*(.25+back*1.4);
 vec3 c=mix(body,refl,F)+sp;
 /* 흰 물결: 실제 풍속에 맞춘 넓이만큼 마루에만 */
 vec2 wv=uW[1].xy,cp=vec2(dot(p,wv),dot(p,vec2(-wv.y,wv.x)));float nz=texture2D(uRip,p/67.+vec2(uT*.004,0.)).b,n2=texture2D(uRip,vec2(cp.x/9.,cp.y/23.)-vec2(uT*.02,0.)).b,n3=texture2D(uRip,(p*r3)/4.7+vec2(uT*.016)).b,n4=texture2D(uRip,(p*r2)/1.9).b;float cov=clamp(3.84e-6*pow(max(U,.1),3.41)*2.6,0.,.22)*smoothstep(.04,.5,e);
 float cr=hb/(sqrt(sb)+.004)+(nz-.5)*1.3+(n2-.5)*1.5,th=mix(3.1,1.35,clamp(sqrt(cov)*2.2,0.,1.)),br=n3*.55+n4*.45;float fo=smoothstep(th,th+1.1,cr);fo=smoothstep(.62-.52*fo,.92-.30*fo,br)*smoothstep(0.,.35,fo);
 float lee=smoothstep(th-1.1,th+.2,cr)*smoothstep(.55,.80,n2*.5+n3*.5)*.30;vec2 wp=vec2(dot(p,wd),dot(p,vec2(-wd.y,wd.x)));wp.y+=9.*vn(p/53.)+3.*vn(p/17.);float stk=texture2D(uRip,vec2(wp.x/150.,wp.y/29.)).b;lee=max(lee,smoothstep(.62,.95,stk)*.20*smoothstep(13.,20.,U)*smoothstep(.2,.7,e)*(.4+.6*n3));fo=max(fo,lee)*smoothstep(0.,.010,cov);
 fo=mix(cov*.9*(.5+nz),fo,clamp((40./fp-1.)*.16,0.,1.));
 float hl=uHs.x*min(1.,e*1.35),wl=4.+hl*11.;float ed=smoothstep(-wl,-.5,sd)*step(sd,3.)*smoothstep(.35,1.6,hl);float su=.5+.5*sin(uT*.62+nz*11.+dot(p,vec2(.021,.017)));fo=max(fo,ed*smoothstep(.62-.40*ed*(.5+.5*su),.86-.30*ed,br*.75+n2*.25));fo=clamp(fo,0.,1.);
 c=mix(c,vec3(.88,.92,.94)*(ir*.80),fo*.88);
 /* 불빛이 물에 번진다 */
 if(uNight>.02&&sd>-1600.){vec2 vd=-normalize(V.xz+1e-4);vec3 gl=vec3(0);float jn=(n2-.5)*26.;for(int j=1;j<7;j++){float fj=float(j);vec2 q=p+vd*(fj*fj*(5.+min(D,3000.)*.0055)+jn)+vec2(-vd.y,vd.x)*(n3-.5)*(8.+D*.006);vec3 t=texture2D(uGlowT,clamp((q-uBox.xy)/(uBox.zw-uBox.xy),0.,1.)).rgb;gl+=t*t*(1.2-.13*fj);}c+=gl*uNight*(.02+.46*F)*(.10+2.6*n2*n2*n3);}
 float fg=1.-exp(-pow(D*uFog,2.));vec3 fd=normalize(vec3(-V.x,.012,-V.z));c=mix(c,skyBase(fd),fg);gl_FragColor=vec4(c,1.);
 #include <tonemapping_fragment>
 #include <colorspace_fragment>
}`});
const sea=new T.Mesh(g,mat);sea.frustumCulled=false;
/* ---- 해와 달 ---- */
const rad=Math.PI/180,LA=35.47*rad,LO=129.39;
function body(t){const n=t/864e5+2440587.5-2451545,g=(357.528+.9856003*n)*rad,l=(280.46+.9856474*n+1.915*Math.sin(g)+.02*Math.sin(2*g))*rad,eps=23.439*rad;
 const eq=(L,B)=>({ra:Math.atan2(Math.sin(L)*Math.cos(eps)-Math.tan(B)*Math.sin(eps),Math.cos(L)),de:Math.asin(Math.sin(B)*Math.cos(eps)+Math.cos(B)*Math.sin(eps)*Math.sin(L))});
 const st=(280.46062+360.98564737*n+LO)*rad,to=o=>{const H=st-o.ra,al=Math.asin(Math.sin(LA)*Math.sin(o.de)+Math.cos(LA)*Math.cos(o.de)*Math.cos(H)),az=Math.atan2(-Math.sin(H),Math.tan(o.de)*Math.cos(LA)-Math.sin(LA)*Math.cos(H));return{al,az}};
 const Lm=(218.316+13.176396*n)*rad,Mm=(134.963+13.064993*n)*rad,Fm=(93.272+13.22935*n)*rad,lm=Lm+6.289*rad*Math.sin(Mm),bm=5.128*rad*Math.sin(Fm);
 return{s:to(eq(l,0)),m:to(eq(lm,bm)),ph:(1-Math.cos(lm-l))/2}}
const K=[[-90,[.0030,.0056,.0125],[.0105,.0150,.0240],[0,0,0],[0,0,0]],[-14,[.0040,.0076,.0175],[.0150,.0200,.0310],[.004,.002,.001],[0,0,0]],[-7,[.012,.024,.062],[.052,.060,.092],[.22,.10,.045],[0,0,0]],[-2,[.045,.085,.19],[.25,.225,.255],[1.0,.42,.16],[.25,.07,.02]],[2,[.085,.16,.34],[.46,.42,.42],[1.5,.74,.30],[2.1,.86,.30]],[8,[.055,.150,.42],[.36,.47,.62],[.95,.62,.34],[5.2,3.4,1.9]],[20,[.042,.145,.47],[.31,.48,.70],[.62,.54,.40],[6.6,5.4,4.0]],[45,[.034,.130,.48],[.27,.46,.72],[.45,.45,.40],[7.2,6.4,5.3]],[90,[.032,.125,.48],[.26,.46,.73],[.45,.45,.40],[7.4,6.7,5.7]]];
const st={al:0,night:0,sunK:1,amb:new T.Color(),hor:new T.Color(),sun:new T.Vector3(),key:new T.Color(),moon:new T.Vector3(),moonK:0};const tmp=[0,0,0];
function sky(t,cloud,vis){const b=body(t),al=b.s.al/rad;let i=0;while(i<K.length-2&&al>K[i+1][0])i++;const f=T.MathUtils.smoothstep(al,K[i][0],K[i+1][0]);const mix=(j,o)=>{for(let c=0;c<3;c++)tmp[c]=K[i][j][c]+(K[i+1][j][c]-K[i][j][c])*f;o.setRGB(...tmp)};
 mix(1,U.uZen.value);mix(2,U.uHor.value);mix(3,U.uGlow.value);mix(4,U.uSunC.value);const v3=(o,q)=>o.set(Math.sin(q.az)*Math.cos(q.al),Math.sin(q.al),-Math.cos(q.az)*Math.cos(q.al));v3(U.uSun.value,b.s);v3(U.uMoon.value,b.m);
 U.uCloud.value=cloud;U.uMoonP.value=b.ph*T.MathUtils.smoothstep(b.m.al,-.02,.12);const nt=U.uNight.value=1-T.MathUtils.smoothstep(al,-8,3);U.uFog.value=1.55/Math.max(3500,vis*1000);
 const ov=T.MathUtils.smoothstep(cloud,.45,1);st.al=al;st.night=nt;st.sun.copy(U.uSun.value);st.sunK=1-.93*ov;const z=U.uZen.value,h=U.uHor.value,lum=h.r*.3+h.g*.55+h.b*.15;st.amb.setRGB(z.r*.55+h.r*.55,z.g*.55+h.g*.55,z.b*.55+h.b*.55).lerp(new T.Color(lum*1.02,lum*1.0,lum*.97),.42).lerp(new T.Color(lum*.92,lum*.97,lum*1.03),ov).multiplyScalar(1.15);WU.uAmb.value.copy(st.amb);
 st.hor.copy(h).lerp(new T.Color(.92*lum*.63,.97*lum*.63,1.04*lum*.63),T.MathUtils.smoothstep(cloud,.35,1)*.93);st.key.copy(U.uSunC.value).multiplyScalar(st.sunK);st.moon.copy(U.uMoon.value);st.moonK=nt*U.uMoonP.value*(1-.85*ov);return st}
/* ---- 파도: 부이의 유의파고·주기·파향으로 만든 열 가지 물결 ---- */
let seed='',amp=[],ph=new Float64Array(NW),om=new Float64Array(NW),gain=1;const LAM=[1.22,.90,.60,.37,.215,.12,.066],rs=[.10,-.24,.33,-.42,.55,-.66,.80],lam=new Float64Array(NW);
function waves(dt,s,full){const tp=Math.max(3.2,s.tp||6),k0=Math.round(tp*2)/2,d0=Math.round((s.wo??60)/11.25)*11.25,w0=Math.round((s.id??0)/22.5)*22.5,kk=k0+'|'+d0+'|'+w0;
 if(kk!=seed){if(seed)gain=.15;seed=kk;const lp=1.56*k0*k0*.86;let sm=0;const a=[];for(let i=0;i<NW;i++){let L,th;if(i<7){L=lp*LAM[i];th=d0*rad+rs[i]*(i<4?1:1.1);const f=Math.sqrt(1.56/L)*k0,e=Math.pow(f,-5)*Math.exp(-1.25*Math.pow(f,-4))*Math.pow(2.6,Math.exp(-.5*((f-1)/.08)**2));a[i]=Math.sqrt(e*f*[.16,.22,.24,.27,.30,.32,.32][i]);sm+=a[i]*a[i]/2}else{L=[13,7.4,4.3][i-7];th=(s.id??0)*rad+[.25,-.4,.55][i-7];a[i]=0}
   lam[i]=L;const k=6.2831853/L;W.uW.value[i].set(-Math.sin(th),Math.cos(th),k,0);om[i]=Math.sqrt(9.81*k);W.uV.value[i].w=L;W.uV.value[i].y=i<7?.72:.5}
  amp=a.map(x=>x/Math.sqrt(sm));const i0=((d0%360+360)%360)/45,j=Math.floor(i0);W.uDir.value.set(j%8,(j+1)%8,i0-j)}
 gain=full?1:Math.min(1,gain+dt*1.1);const so=(s.cs??s.hs*.56)/4,si=s.chop/4;for(let i=0;i<NW;i++){ph[i]=(ph[i]+om[i]*dt)%6.2831853;const w=W.uW.value[i],v=W.uV.value[i];w.w=i<7?amp[i]*so*gain:0;v.x=ph[i];v.z=i<7?0:si*[1.02,.78,.52][i-7]*gain}
 WU.uT.value+=dt;WU.uHs.value.set(s.cs??s.hs*.56,s.chop);const wa=((s.wd??0)+90)*rad;WU.uWind.value.set(Math.cos(wa),Math.sin(wa),s.ws??5,s.iw??4);W.uTide.value+=(((s.td??42)/100-.42)-W.uTide.value)*Math.min(1,dt*3)}
/* 가림 정도(0~1)를 CPU에서도 읽는다 */
const ed=A.expoData,ew=768,eh=1024;function expoAt(x,z){const b=A.box,u=Math.max(0,Math.min(ew-1,((x-b[0])/(b[2]-b[0])*ew)|0)),v=Math.max(0,Math.min(eh-1,((z-b[1])/(b[3]-b[1])*eh)|0)),d=W.uDir.value,g=i=>ed[((i>>2)*eh+v)*3072+(i&3)*ew+u]/255;return g(d.x)*(1-d.z)+g(d.y)*d.z}
function motion(x,z,hd,L,B,o){const e=expoAt(x,z),fx=Math.sin(hd),fz=-Math.cos(hd);let y=0,p=0,r=0;for(let i=0;i<NW;i++){const w=W.uW.value[i],v=W.uV.value[i],A=w.w*e+v.z;if(A<.002)continue;const al=Math.abs(w.x*fx+w.y*fz),Le=L*al+B*(1-al),q=Math.max(0,Math.min(1,(lam[i]/Le-.35)/1.5));if(q<=0)continue;const f=w.z*(w.x*x+w.y*z)-v.x,c=Math.cos(f)*w.z*A*q;y+=A*q*Math.sin(f);p+=c*(w.x*fx+w.y*fz);r+=c*(w.x*-fz+w.y*fx)}o.y=y+W.uTide.value;o.p=p*.9;o.r=r*1.7;o.e=e;return o}
function heightAt(x,z){const e=expoAt(x,z);let y=0;for(let i=0;i<NW;i++){const w=W.uW.value[i],v=W.uV.value[i];y+=(w.w*e+v.z)*Math.sin(w.z*(w.x*x+w.y*z)-v.x)}return y+W.uTide.value}
let envT=9;function bake(dt,force){envT+=dt;if(envT>.12||force){envT=0;const o=R.getRenderTarget(),tm=R.toneMapping;R.toneMapping=T.NoToneMapping;R.setRenderTarget(rt);R.render(qs,qc);R.setRenderTarget(o);R.toneMapping=tm}}
return{dome,sea,U,W,WU,rip,sky,waves,motion,heightAt,expoAt,bake,state:st,center(c){WU.uC.value.copy(c)}}}
