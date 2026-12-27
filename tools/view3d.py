#!/usr/bin/env python3
"""
view3d.py - the 3D view (IMPROVEMENTS_3D.md, 3D-9): one HTML file that opens in any browser,
with no internet and nothing to install. It holds the draped garments from drape.py and draws
them with the browser's own WebGL; no 3D library is used.

    view3d.write(path, results)        results: what drape.drape_garment returns

Drag to turn, wheel to zoom, right-drag to move. Add #front, #side or #back, and ,gap,
,stretch or ,inside to the address to open it that way (used for test pictures).
"""
import base64
import json
import os

import numpy as np


def _b64(a, kind):
    return base64.b64encode(np.ascontiguousarray(a).astype(kind).tobytes()).decode("ascii")


def _paint(p):
    return None if p is None else dict(pos=_b64(p[0], "<f4"), nor=_b64(p[1], "<f4"), rg=_b64(p[2][:, :2], "<f4"), b=_b64(p[2][:, 2], "<f4"), tri=_b64(p[3], "<u4"))


def _scene(r):
    V, T, N = r["body"]
    return dict(title=r["title"], who=r["who"], pieces=r["pieces"], knit=bool(r["knit"]), belt=bool(r["belt"]), problems=r["problems"],
                left=", ".join(r.get("left_out") or []),
                pos=_b64(r["pos"], "<f4"), nor=_b64(r["normal"], "<f4"), flat=_b64(r["flat"], "<f4"),
                piece=_b64(r["piece"], "<f4"), stretch=_b64(100 * r["stretch"], "<f4"), gap=_b64(r["gap"], "<f4"),
                tri=_b64(r["tri"], "<u4"), seams=_b64(r["seams"], "<u4"),
                paint=_paint(r.get("paint")), inside=_paint(r.get("inside")),
                bpos=_b64(V, "<f4"), bnor=_b64(N, "<f4"), btri=_b64(T, "<u4"), height=float(V[:, 1].max()))


def write(path, results):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    data = json.dumps([_scene(r) for r in results]).replace("</", "<\\/")
    with open(path, "w", encoding="utf-8") as f:
        import pane3d
        rgb = "".join("%s i==%d?vec3(%s)" % (":" if i else "", i, ",".join("%.3f" % v for v in c)) for i, c in enumerate(pane3d.PALETTE[:-1]))
        last = ":vec3(%s)" % ",".join("%.3f" % v for v in pane3d.PALETTE[-1])
        page = PAGE.replace("/*COUNT*/6", str(len(pane3d.PALETTE))).replace("/*COLOURS*/vec3(.5)", (rgb + last).strip())
        f.write(page.replace("/*DATA*/[]", data))
    return path


PAGE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>3D fit preview</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
html,body{margin:0;height:100%;overflow:hidden;background:#e9e7e2;color:#24262b;font:15px/1.45 "Segoe UI",system-ui,sans-serif}
canvas{position:absolute;inset:0;width:100%;height:100%;touch-action:none;cursor:grab}
#panel{position:absolute;left:16px;top:16px;width:250px;background:#fffffff0;border-radius:10px;padding:14px 16px;box-shadow:0 1px 6px #0002}
h1{font-size:17px;margin:0 0 2px}h2{font-size:12px;margin:14px 0 5px;color:#666a72;font-weight:600}
.row{display:flex;flex-wrap:wrap;gap:6px}
button{font:inherit;font-size:14px;padding:4px 10px;border:1px solid #c9c7c1;background:#fff;border-radius:6px;cursor:pointer}
button.on{background:#2d4a6d;color:#fff;border-color:#2d4a6d}
button:focus-visible{outline:2px solid #2d4a6d;outline-offset:2px}
#bar{height:12px;border-radius:3px;margin-top:10px}#ends{display:flex;justify-content:space-between;font-size:12px;color:#555}
#legend{display:none}p{margin:10px 0 0;font-size:12.5px;color:#555}#warn{color:#a03020}
</style></head><body><canvas id="c" aria-label="3D view of the garment on the dress form"></canvas>
<div id="panel"><h1 id="title"></h1><div id="who" style="color:#666a72;font-size:13px"></div>
<h2>Garment</h2><div class="row" id="garments"></div>
<h2>Colour</h2><div class="row" id="modes"></div>
<div id="legend"><div id="bar"></div><div id="ends"><span id="lo"></span><span id="mid"></span><span id="hi"></span></div></div>
<h2>View</h2><div class="row" id="views"></div>
<h2>Show</h2><div class="row" id="shows"></div>
<p id="warn"></p><p id="left"></p><p id="belt">The waist edge is held in place, so this can't show it slipping down.</p>
<p>Drag to turn, wheel to zoom, right-drag to move. An early preview: the form's depth and the
fabric's stretch are estimates, and it has not been checked against a sewn garment.</p></div>
<script>
const S=/*DATA*/[];
const $=i=>document.getElementById(i),cv=$("c"),gl=cv.getContext("webgl2",{antialias:true,preserveDrawingBuffer:true});
if(!gl)$("warn").textContent="This browser cannot show 3D (WebGL 2 is off).";
const dec=(s,T)=>{const b=atob(s),u=new Uint8Array(b.length);for(let i=0;i<b.length;i++)u[i]=b.charCodeAt(i);return new T(u.buffer)};
const VS=`#version 300 es
in vec3 p;in vec3 n;in vec2 f;in float k;in float v;uniform mat4 M;uniform float lift;
out vec3 N;out vec2 F;out float K,V;out vec3 W;void main(){N=n;F=f;K=k;V=v;W=p;gl_Position=M*vec4(p+n*lift,1.);}`;
const FS=`#version 300 es
precision highp float;in vec3 N;in vec2 F;in float K,V;in vec3 W;uniform int mode;uniform vec3 eye;uniform vec2 range;uniform bool grid;uniform vec3 base;out vec4 o;
vec3 pal(float k){int i=int(k+.5)%/*COUNT*/6;return /*COLOURS*/vec3(.5);}
vec3 ramp(float t){t=clamp(t,0.,1.);vec3 a=vec3(.78,.20,.16),b=vec3(.93,.80,.42),c=vec3(.42,.66,.42),d=vec3(.24,.45,.72);
return t<.33?mix(a,b,t/.33):t<.6?mix(b,c,(t-.33)/.27):mix(c,d,(t-.6)/.4);}
void main(){vec3 n=normalize(N),e=normalize(eye-W);bool back=dot(n,e)<0.;if(back)n=-n;
vec3 c=base;if(mode==4)c=vec3(F,K);if(mode==1)c=pal(K);if(mode==2){float t=clamp((V-range.x)/(range.y-range.x),0.,1.);c=t<.4?mix(vec3(.93,.88,.76),vec3(.45,.70,.72),t/.4):mix(vec3(.45,.70,.72),vec3(.14,.27,.50),(t-.4)/.6);}if(mode==3)c=ramp(1.-(V-range.x)/(range.y-range.x));
if(mode>0&&back)c*=.72;
if(mode>0&&grid){vec2 g=abs(fract(F/50.-.5)-.5)*50.,w=max(fwidth(F),vec2(.01));float l=1.-min(smoothstep(0.6,0.6+1.5*w.x,g.x),smoothstep(0.6,0.6+1.5*w.y,g.y));c=mix(c,c*.55,l*.8);}
float d=max(dot(n,normalize(e+vec3(.35,.75,.2))),0.),b=max(dot(n,normalize(vec3(-.7,.2,.3)+.4*e)),0.),r=pow(1.-max(dot(n,e),0.),3.);
o=vec4(c*(.40+.62*d+.20*b)+.05*r,1.);}`;
function sh(t,s){const x=gl.createShader(t);gl.shaderSource(x,s);gl.compileShader(x);if(!gl.getShaderParameter(x,gl.COMPILE_STATUS))throw gl.getShaderInfoLog(x);return x}
const P=gl.createProgram();gl.attachShader(P,sh(gl.VERTEX_SHADER,VS));gl.attachShader(P,sh(gl.FRAGMENT_SHADER,FS));gl.linkProgram(P);gl.useProgram(P);
const U=n=>gl.getUniformLocation(P,n);
function buf(name,data,size){const l=gl.getAttribLocation(P,name);if(l<0)return;const b=gl.createBuffer();gl.bindBuffer(gl.ARRAY_BUFFER,b);gl.bufferData(gl.ARRAY_BUFFER,data,gl.STATIC_DRAW);gl.enableVertexAttribArray(l);gl.vertexAttribPointer(l,size,gl.FLOAT,false,0,0)}
function vao(a,idx){const v=gl.createVertexArray();gl.bindVertexArray(v);for(const[n,d,s]of a)buf(n,d,s);const i=gl.createBuffer();gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER,i);gl.bufferData(gl.ELEMENT_ARRAY_BUFFER,idx,gl.STATIC_DRAW);return{v,n:idx.length}}
for(const s of S){const p=dec(s.pos,Float32Array),n=dec(s.nor,Float32Array),f=dec(s.flat,Float32Array),k=dec(s.piece,Float32Array),t=dec(s.tri,Uint32Array);
s.st=vao([["p",p,3],["n",n,3],["f",f,2],["k",k,1],["v",dec(s.stretch,Float32Array),1]],t);
s.gp=vao([["p",p,3],["n",n,3],["f",f,2],["k",k,1],["v",dec(s.gap,Float32Array),1]],t);
s.sm=vao([["p",p,3],["n",n,3]],dec(s.seams,Uint32Array));
const pv=q=>vao([["p",dec(q.pos,Float32Array),3],["n",dec(q.nor,Float32Array),3],["f",dec(q.rg,Float32Array),2],["k",dec(q.b,Float32Array),1]],dec(q.tri,Uint32Array));
if(s.paint)s.pt=pv(s.paint);if(s.inside)s.it=pv(s.inside);
s.bd=vao([["p",dec(s.bpos,Float32Array),3],["n",dec(s.bnor,Float32Array),3]],dec(s.btri,Uint32Array));
let lo=1e9,hi=-1e9;for(let i=1;i<p.length;i+=3){lo=Math.min(lo,p[i]);hi=Math.max(hi,p[i])}s.mid=(lo+hi)/2;s.tall=hi-lo}
let cur=0,mode="fabric",yaw=.5,pitch=.08,dist=2400,pan=[0,0],show={body:true,garment:true,seams:true,details:true,grid:true};
const mul=(a,b)=>{const o=new Float32Array(16);for(let i=0;i<4;i++)for(let j=0;j<4;j++)for(let k=0;k<4;k++)o[j*4+i]+=a[k*4+i]*b[j*4+k];return o};
function draw(){const r=devicePixelRatio||1,w=cv.clientWidth*r|0,h=cv.clientHeight*r|0;if(cv.width!=w||cv.height!=h){cv.width=w;cv.height=h}
gl.viewport(0,0,w,h);gl.clearColor(.913,.906,.886,1);gl.clear(gl.COLOR_BUFFER_BIT|gl.DEPTH_BUFFER_BIT);gl.enable(gl.DEPTH_TEST);const s=S[cur];if(!s)return;
const cy=Math.cos(yaw),sy=Math.sin(yaw),cp=Math.cos(pitch),sp=Math.sin(pitch),R=[cy,0,-sy],B=[sy*cp,sp,cy*cp],T=[-sy*sp,cp,-cy*sp],shift=w>900*r?-.07:0;
const at=[R[0]*pan[0]+T[0]*pan[1],s.mid+T[1]*pan[1],R[2]*pan[0]+T[2]*pan[1]],E=at.map((v,i)=>v+B[i]*dist),dt=(a,b)=>a[0]*b[0]+a[1]*b[1]+a[2]*b[2];
const V=new Float32Array([R[0],T[0],B[0],0,R[1],T[1],B[1],0,R[2],T[2],B[2],0,-dt(R,E),-dt(T,E),-dt(B,E),1]),f=2.6,n=100,z=9000;
const Q=new Float32Array([f*h/w,0,0,0,0,f,0,0,shift,0,(z+n)/(n-z),-1,0,0,2*z*n/(n-z),0]);
gl.uniformMatrix4fv(U("M"),false,mul(Q,V));gl.uniform3f(U("eye"),...E);gl.uniform1f(U("lift"),0);
if(show.body){gl.uniform1i(U("mode"),0);gl.uniform3f(U("base"),.80,.76,.71);gl.bindVertexArray(s.bd.v);gl.drawElements(gl.TRIANGLES,s.bd.n,gl.UNSIGNED_INT,0)}
if(show.garment){gl.uniform1i(U("grid"),show.grid?1:0);gl.uniform1i(U("mode"),mode=="fabric"?1:mode=="inside"?0:mode=="gap"?2:3);gl.uniform3f(U("base"),.90,.90,.92);
if(mode=="gap")gl.uniform2f(U("range"),0,60);else gl.uniform2f(U("range"),0,s.knit?20:3);
const g=mode=="gap"?s.gp:s.st;gl.bindVertexArray(g.v);gl.drawElements(gl.TRIANGLES,g.n,gl.UNSIGNED_INT,0);
const pt=mode=="inside"?s.it:mode=="fabric"&&show.details?s.pt:null;
if(pt){gl.uniform1i(U("grid"),0);gl.uniform1i(U("mode"),4);gl.bindVertexArray(pt.v);gl.drawElements(gl.TRIANGLES,pt.n,gl.UNSIGNED_INT,0)}
if(show.seams){gl.uniform1i(U("mode"),0);gl.uniform1f(U("lift"),1.5);gl.uniform3f(U("base"),.10,.10,.13);gl.bindVertexArray(s.sm.v);gl.drawElements(gl.LINES,s.sm.n,gl.UNSIGNED_INT,0)}}}
const views={Front:[0,.05],"Three-quarter":[.6,.08],Side:[Math.PI/2,.05],Back:[Math.PI,.05]};
function btn(box,label,on,f){const b=document.createElement("button");b.textContent=label;b.className=on?"on":"";b.setAttribute("aria-pressed",on);b.onclick=()=>{f();ui()};$(box).append(b)}
function pick(i){cur=i;if(mode=="inside"&&!S[i].it)mode="fabric";pan=[0,0];dist=Math.max(1700,S[i].tall*3.6)}
function ui(){for(const b of["garments","modes","views","shows"])$(b).textContent="";const s=S[cur];$("title").textContent=s.title;$("who").textContent="Measurements: "+s.who;
S.forEach((g,i)=>btn("garments",g.title,i==cur,()=>pick(i)));
for(const[k,l]of[["fabric","Pieces"],...(s.it?[["inside","Inside"]]:[]),["gap","Room"],["stretch","Stretch"]])btn("modes",l,mode==k,()=>mode=k);
for(const k in views)btn("views",k,false,()=>{[yaw,pitch]=views[k]});
for(const[k,l]of[["body","Body"],["garment","Garment"],["seams","Seams"],["details","Pockets, buttons"],["grid","50 mm grid"]])btn("shows",l,show[k],()=>show[k]=!show[k]);
$("legend").style.display=mode=="fabric"||mode=="inside"?"none":"block";const c=mode=="gap"?"#ede0c2,#73b3b8 40%,#244580":"#c73329,#edcc6b 33%,#6ba86b 60%,#3d73b8";
$("bar").style.background="linear-gradient(to right,"+c+")";const L=mode=="gap"?["touching","25 mm","60 mm away"]:s.knit?["20% stretched","","relaxed"]:["3% stretched","","relaxed"];
$("lo").textContent=L[0];$("mid").textContent=L[1];$("hi").textContent=L[2];$("belt").style.display=s.belt?"block":"none";$("left").textContent=s.left?"Not shown: "+s.left+".":"";$("warn").textContent=s.problems.length?"Check: "+s.problems.join("; ")+".":"";draw()}
let drag=null;cv.onpointerdown=e=>{drag=[e.clientX,e.clientY,e.button||e.shiftKey];cv.setPointerCapture(e.pointerId)};cv.onpointerup=()=>drag=null;cv.oncontextmenu=e=>e.preventDefault();
cv.onpointermove=e=>{if(!drag)return;const x=e.clientX-drag[0],y=e.clientY-drag[1];if(drag[2]){const k=dist/(1.3*cv.clientHeight);pan[0]-=x*k;pan[1]+=y*k}else{yaw-=x*.008;pitch=Math.max(-1.5,Math.min(1.5,pitch+y*.008))}drag[0]=e.clientX;drag[1]=e.clientY;draw()};
cv.addEventListener("wheel",e=>{e.preventDefault();dist=Math.max(400,Math.min(7000,dist*Math.exp(e.deltaY*.001)));draw()},{passive:false});
addEventListener("resize",draw);
if(S.length){pick(0);for(const h of location.hash.slice(1).split(",")){if(+h<S.length&&h!=="")pick(+h);for(const k in views)if(k.toLowerCase()==h)[yaw,pitch]=views[k];if(h=="gap"||h=="stretch"||h=="inside"&&S[cur].it)mode=h}ui()}
</script></body></html>
"""
