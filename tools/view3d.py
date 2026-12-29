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
import math
import os
import struct

import numpy as np


def _b64(a, kind):
    return base64.b64encode(np.ascontiguousarray(a).astype(kind).tobytes()).decode("ascii")


def _paint(p):
    return None if p is None else dict(pos=_b64(p[0], "<f4"), nor=_b64(p[1], "<f4"), rg=_b64(p[2][:, :2], "<f4"), b=_b64(p[2][:, 2], "<f4"), tri=_b64(p[3], "<u4"))


def _scene(r):
    V, T, N = r["body"]
    return dict(title=r["title"], who=r["who"], pieces=r["pieces"], knit=bool(r["knit"]), belt=bool(r["belt"]), problems=r["problems"],
                left=", ".join(r.get("left_out") or []), trust=r.get("trust") or "",
                pos=_b64(r["pos"], "<f4"), nor=_b64(r["normal"], "<f4"), flat=_b64(r["flat"], "<f4"),
                piece=_b64(r["piece"], "<f4"), stretch=_b64(100 * r["stretch"], "<f4"), gap=_b64(r["gap"], "<f4"),
                tri=_b64(r["tri"], "<u4"), seams=_b64(r["seams"], "<u4"),
                paint=_paint(r.get("paint")), inside=_paint(r.get("inside")),
                bpos=_b64(V, "<f4"), bnor=_b64(N, "<f4"), btri=_b64(T, "<u4"), height=float(V[:, 1].max()))


def by_colour(items):
    """[(points, directions, triangles, colour)] with the ones of one colour in one."""
    groups = {}
    for V, N, T, rgb in items:
        if len(T):
            groups.setdefault(tuple(round(float(v), 3) for v in rgb), []).append((V, N, T))
    out = []
    for rgb, q in groups.items():
        o = np.cumsum([0] + [len(V) for V, _, _ in q])
        out.append((np.vstack([V for V, _, _ in q]), np.vstack([N for _, N, _ in q]), np.vstack([np.asarray(T) + k for (_, _, T), k in zip(q, o)]), rgb))
    return out


def glb(path, parts, film=None):
    """parts: [(name, points in mm, directions, triangles, colour)] as one binary glTF 2.0 file: metres, Y up, the front to +Z. It opens in 3D Viewer,
    Blender and anything else that reads the open format (3D-9). Only the points that are used are written.
    film: (seconds, [[(points, directions) of each part] of each moment after the first]): the parts are the first moment, each later one is a shape (a morph target)
    they are blended to, and an animation called "movement" plays them. A program that plays no animations shows the first moment."""
    blob, views, acc, meshes, nodes, mats = bytearray(), [], [], [], [], []

    def put(a, kind, target, comp, **more):
        while len(blob) % 4:
            blob.append(0)
        raw = np.ascontiguousarray(a).astype(kind).tobytes()
        views.append(dict(buffer=0, byteOffset=len(blob), byteLength=len(raw), **({"target": target} if target else {})))
        blob.extend(raw)
        acc.append(dict(bufferView=len(views) - 1, componentType=comp, count=len(a), **more))
        return len(acc) - 1

    def points(V, N, used):
        N = np.asarray(N, float)[used]
        L = np.linalg.norm(N, axis=1)
        return np.asarray(V, float)[used].astype(np.float32) / np.float32(1000.0), np.where(L[:, None] > 1e-9, N / np.maximum(L, 1e-9)[:, None], (0.0, 1.0, 0.0)).astype(np.float32)
    span = lambda a: dict(min=[float(v) for v in a.min(0)], max=[float(v) for v in a.max(0)])
    for k, (name, V, N, T, rgb) in enumerate(parts):
        used, T = np.unique(np.asarray(T), return_inverse=True)
        if not len(used):
            continue
        V, N = points(V, N, used)
        lin = [round(float(v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4), 4) for v in np.clip(np.asarray(rgb, float), 0, 1)]      # (glTF wants linear light)
        mats.append(dict(name=name, doubleSided=True, pbrMetallicRoughness=dict(baseColorFactor=lin + [1.0], metallicFactor=0.0, roughnessFactor=0.9)))
        prim = dict(attributes=dict(POSITION=put(V, "<f4", 34962, 5126, type="VEC3", **span(V)),
                                    NORMAL=put(N, "<f4", 34962, 5126, type="VEC3")), indices=put(T.reshape(-1), "<u4", 34963, 5125, type="SCALAR"), material=len(mats) - 1)
        meshes.append(dict(name=name, primitives=[prim]))
        if film:
            later = [[a - b for a, b in zip(points(*moment[k], used), (V, N))] for moment in film[1]]
            prim["targets"] = [dict(POSITION=put(dV, "<f4", 34962, 5126, type="VEC3", **span(dV)), NORMAL=put(dN, "<f4", 34962, 5126, type="VEC3")) for dV, dN in later]
            meshes[-1].update(weights=[0.0] * len(later), extras=dict(targetNames=["%.2f s" % t for t in film[0][1:]]))
        nodes.append(dict(name=name, mesh=len(meshes) - 1))
    more = {}
    if film and nodes:
        t = np.asarray(film[0], np.float32).reshape(-1, 1)
        at = put(t, "<f4", None, 5126, type="SCALAR", **span(t))
        on = put(np.eye(len(t), dtype=np.float32)[:, 1:].reshape(-1, 1), "<f4", None, 5126, type="SCALAR")       # (at each moment its own shape alone, between two of them a mix)
        more = dict(animations=[dict(name="movement", samplers=[dict(input=at, output=on, interpolation="LINEAR")],
                                     channels=[dict(sampler=0, target=dict(node=n, path="weights")) for n in range(len(nodes))])])
    while len(blob) % 4:
        blob.append(0)
    head = json.dumps(dict(asset=dict(version="2.0", generator="Sewing Pattern Maker"), scene=0, scenes=[dict(nodes=list(range(len(nodes))))], nodes=nodes, meshes=meshes,
                           materials=mats, accessors=acc, bufferViews=views, buffers=[dict(byteLength=len(blob))], **more), separators=(",", ":")).encode("utf-8")
    head += b" " * (-len(head) % 4)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "wb") as f:
        f.write(struct.pack("<4sII", b"glTF", 2, 28 + len(head) + len(blob)) + struct.pack("<I4s", len(head), b"JSON") + head + struct.pack("<I4s", len(blob), b"BIN\0") + bytes(blob))
    return path


def save(path, parts):
    """The parts in the format the name asks for: .obj (with its .mtl), .png (a picture) or .glb."""
    if path.lower().endswith(".obj"):
        import mesh
        return mesh.write_obj(path, parts)
    return (picture if path.lower().endswith(".png") else glb)(path, parts)


def read_glb(path, at=None):
    """[(name, points in mm, triangles, colour)] of a file glb() wrote: for the tests, from the format's own description. at: seconds into its movement."""
    with open(path, "rb") as f:
        raw = f.read()
    magic, version, size = struct.unpack("<4sII", raw[:12])
    n, kind = struct.unpack("<I4s", raw[12:20])
    if magic != b"glTF" or version != 2 or size != len(raw) or kind != b"JSON":
        raise ValueError("not a glTF 2 file")
    d = json.loads(raw[20:20 + n])
    data = raw[28 + n:]

    def get(k):
        a = d["accessors"][k]
        v = d["bufferViews"][a["bufferView"]]
        t, w = {5126: "<f4", 5125: "<u4"}[a["componentType"]], {"VEC3": 3, "SCALAR": 1}[a["type"]]
        return np.frombuffer(data, t, a["count"] * w, v["byteOffset"]).reshape(-1, w)
    out, mix = [], None
    if at is not None:
        s = d["animations"][0]["samplers"][0]
        t = get(s["input"])[:, 0]
        w = get(s["output"]).reshape(len(t), -1)
        mix = [np.interp(at, t, w[:, i]) for i in range(w.shape[1])]
    for node in d["nodes"]:
        p = d["meshes"][node["mesh"]]["primitives"][0]
        V = get(p["attributes"]["POSITION"]) + (0.0 if mix is None else sum(k * get(q["POSITION"]) for k, q in zip(mix, p["targets"])))
        out.append((node["name"], V * 1000.0, get(p["indices"]).reshape(-1, 3), d["materials"][p["material"]]["pbrMetallicRoughness"]["baseColorFactor"][:3]))
    return out


def picture(path, parts, w=1400, h=900):
    """The parts of glb() from the front, half from the side and from behind, as a .png."""
    import pane3d
    from PIL import Image
    r, cam = pane3d.renderer(), pane3d.Camera()
    items = [(np.asarray(V, float), np.asarray(N, float), np.asarray(T), rgb) for _, V, N, T, rgb in parts if len(T)]
    o = np.cumsum([0] + [len(i[0]) for i in items])
    V = np.vstack([i[0] for i in items])
    r.set("body", V, np.vstack([i[1] for i in items]), np.vstack([np.broadcast_to(i[3], (len(i[0]), 3)) for i in items]), np.vstack([i[2] + k for i, k in zip(items, o)]))
    cam.mid, cam.dist = float(V[:, 1].min() + V[:, 1].max()) / 2, 1.5 * float(np.ptp(V[:, 1]))
    im = Image.new("RGB", (w, h))
    for i, yaw in enumerate((0.0, 0.8, math.pi)):
        cam.yaw = yaw
        im.paste(r.draw(cam, w // 3, h, (0.98, 0.98, 0.98), grid=False).convert("RGB"), (w // 3 * i, 0))
    r.close()
    im.save(path)
    return path


def glb_of(path, results):
    """What drape.drape_garment returned, as a .glb or .obj: the first garment (one file, one garment) with its pieces, details and the body."""
    import pane3d
    r = results[0]
    V, T, N = r["body"]
    parts = [("body", V, N, T, pane3d.SKIN_RGB)]
    own = np.asarray(r["piece"])[np.asarray(r["tri"])[:, 0]]
    parts += [(n, r["pos"], r["normal"], np.asarray(r["tri"])[own == k], pane3d.PALETTE[k % len(pane3d.PALETTE)]) for k, n in enumerate(r["pieces"]) if (own == k).any()]
    if r.get("paint") is not None:
        P, D, C, t = r["paint"]
        first = np.asarray(C)[np.asarray(t)[:, 0]].round(3)
        for i, rgb in enumerate(np.unique(first, axis=0)):
            parts.append(("details %d" % i, P, D, np.asarray(t)[(first == rgb).all(1)], tuple(rgb)))
    return save(path, parts)


def write(path, results):
    if path.lower().endswith((".glb", ".obj")):
        return glb_of(path, results)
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
<p id="warn"></p><p id="left"></p><p id="trust"></p><p id="belt">The waist edge is held in place, so this can't show it slipping down.</p>
<p>Drag to turn, wheel to zoom, right-drag to move. An early preview: the form's depth and the
fabric's stretch are estimates.</p></div>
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
$("lo").textContent=L[0];$("mid").textContent=L[1];$("hi").textContent=L[2];$("belt").style.display=s.belt?"block":"none";$("left").textContent=s.left?"Not shown: "+s.left+".":"";$("trust").textContent=s.trust;$("warn").textContent=s.problems.length?"Check: "+s.problems.join("; ")+".":"";draw()}
let drag=null;cv.onpointerdown=e=>{drag=[e.clientX,e.clientY,e.button||e.shiftKey];cv.setPointerCapture(e.pointerId)};cv.onpointerup=()=>drag=null;cv.oncontextmenu=e=>e.preventDefault();
cv.onpointermove=e=>{if(!drag)return;const x=e.clientX-drag[0],y=e.clientY-drag[1];if(drag[2]){const k=dist/(1.3*cv.clientHeight);pan[0]-=x*k;pan[1]+=y*k}else{yaw-=x*.008;pitch=Math.max(-1.5,Math.min(1.5,pitch+y*.008))}drag[0]=e.clientX;drag[1]=e.clientY;draw()};
cv.addEventListener("wheel",e=>{e.preventDefault();dist=Math.max(400,Math.min(7000,dist*Math.exp(e.deltaY*.001)));draw()},{passive:false});
addEventListener("resize",draw);
if(S.length){pick(0);for(const h of location.hash.slice(1).split(",")){if(+h<S.length&&h!=="")pick(+h);for(const k in views)if(k.toLowerCase()==h)[yaw,pitch]=views[k];if(h=="gap"||h=="stretch"||h=="inside"&&S[cur].it)mode=h}ui()}
</script></body></html>
"""
