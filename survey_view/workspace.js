import * as THREE from "__THREE_DATA_URL__";

const embedded=JSON.parse(document.getElementById("survey-data").textContent);
const $=id=>document.getElementById(id);
const fmt=(n,d=1)=>typeof n==="number"&&Number.isFinite(n)?n.toFixed(d):"unknown";
const compact=n=>Number(n).toLocaleString();
const finite=n=>typeof n==="number"&&Number.isFinite(n);
const utf8=new TextEncoder();
const SHA256_K = new Uint32Array([
    0x428a2f98,0x71374491,0xb5c0fbcf,0xe9b5dba5,0x3956c25b,0x59f111f1,0x923f82a4,0xab1c5ed5,
    0xd807aa98,0x12835b01,0x243185be,0x550c7dc3,0x72be5d74,0x80deb1fe,0x9bdc06a7,0xc19bf174,
    0xe49b69c1,0xefbe4786,0x0fc19dc6,0x240ca1cc,0x2de92c6f,0x4a7484aa,0x5cb0a9dc,0x76f988da,
    0x983e5152,0xa831c66d,0xb00327c8,0xbf597fc7,0xc6e00bf3,0xd5a79147,0x06ca6351,0x14292967,
    0x27b70a85,0x2e1b2138,0x4d2c6dfc,0x53380d13,0x650a7354,0x766a0abb,0x81c2c92e,0x92722c85,
    0xa2bfe8a1,0xa81a664b,0xc24b8b70,0xc76c51a3,0xd192e819,0xd6990624,0xf40e3585,0x106aa070,
    0x19a4c116,0x1e376c08,0x2748774c,0x34b0bcb5,0x391c0cb3,0x4ed8aa4a,0x5b9cca4f,0x682e6ff3,
    0x748f82ee,0x78a5636f,0x84c87814,0x8cc70208,0x90befffa,0xa4506ceb,0xbef9a3f7,0xc67178f2
]);
const rotr=(word,n)=>(word>>>n)|(word<<(32-n));
function sha256(bytes){
    // FIPS 180-4 SHA-256 for LAN HTTP, where browsers withhold SubtleCrypto.
    const state=new Uint32Array([0x6a09e667,0xbb67ae85,0x3c6ef372,0xa54ff53a,0x510e527f,0x9b05688c,0x1f83d9ab,0x5be0cd19]);
    const words=new Uint32Array(64),padded=new Uint8Array(Math.ceil((bytes.length+9)/64)*64);
    padded.set(bytes);padded[bytes.length]=128;
    const source=new DataView(padded.buffer),bits=bytes.length*8;
    source.setUint32(padded.length-8,Math.floor(bits/4294967296));
    source.setUint32(padded.length-4,bits);
    for(let offset=0;offset<padded.length;offset+=64){
        for(let index=0;index<16;index++)words[index]=source.getUint32(offset+4*index);
        for(let index=16;index<64;index++){
            const a=words[index-15],b=words[index-2];
            words[index]=(rotr(a,7)^rotr(a,18)^(a>>>3))+words[index-16]+(rotr(b,17)^rotr(b,19)^(b>>>10))+words[index-7];
        }
        let [a,b,c,d,e,f,g,h]=state;
        for(let index=0;index<64;index++){
            const first=(h+(rotr(e,6)^rotr(e,11)^rotr(e,25))+((e&f)^(~e&g))+SHA256_K[index]+words[index])|0;
            const second=((rotr(a,2)^rotr(a,13)^rotr(a,22))+((a&b)^(a&c)^(b&c)))|0;
            h=g;g=f;f=e;e=(d+first)|0;d=c;c=b;b=a;a=(first+second)|0;
        }
        state[0]+=a;state[1]+=b;state[2]+=c;state[3]+=d;state[4]+=e;state[5]+=f;state[6]+=g;state[7]+=h;
    }
    return Array.from(state,x=>x.toString(16).padStart(8,"0")).join("");
}
async function hash(data){
    const bytes=typeof data==="string"?utf8.encode(data):new Uint8Array(data);
    if(!globalThis.crypto?.subtle)return sha256(bytes);
    return Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256",bytes)),x=>x.toString(16).padStart(2,"0")).join("");
}
const uid=()=>globalThis.crypto?.randomUUID?crypto.randomUUID():Date.now().toString(36)+"-"+Math.random().toString(36).slice(2);
const sharedRequested=new URLSearchParams(location.search).get("shared")==="1"&&location.protocol.startsWith("http");
let project=embedded, shared=false, connected=false, dirty=false, saving=false, polling=false, db=null;
const storageKey="survey-workspace:"+embedded.project_id;
const accessKey=storageKey+":session-access";
let accessToken="";
function saveAccessToken(value){
    accessToken=value;
    try{if(value)sessionStorage.setItem(accessKey,value);else sessionStorage.removeItem(accessKey);}catch(_){}
}
if(sharedRequested){
    try{accessToken=sessionStorage.getItem(accessKey)||"";}catch(_){}
    const fragment=new URLSearchParams(location.hash.slice(1));
    if(fragment.has("token")){
        saveAccessToken(fragment.get("token"));
        fragment.delete("token");
        history.replaceState(null,"",location.pathname+location.search+(fragment.size?"#"+fragment:""));
    }
}
function apiFetch(path,options={}){
    const headers=new Headers(options.headers);
    if(accessToken)headers.set("Authorization","Bearer "+accessToken);
    return fetch(path,{...options,headers});
}
const layers=new Map();
let active=null, selected=0, theta=.78,phi=.92,radius=100,target=new THREE.Vector3(),drag=null,mouseMoved=0;
let renderCount=0,ready=false,draft=null,editVersion=0,selectedNote=null,annotateArmed=false,conflict=false;
let xrSupported=false,xrActive=false,xrSession=null,xrFrames=0,xrViews=0,xrStarts=0,xrEnds=0,xrPose=null;
let photoTexture=null,livePhotoTexture=null,xrLiveFrame=null,baseImage=null,mapBounds=null;

function message(text,bad=false){$("message").textContent=text;$("message").style.color=bad?"#ffaaa0":"#ffd480";}
function updateSync(){
    $("sync").classList.toggle("warn",shared&&!connected||dirty);
    $("sync").textContent=shared?(connected?"Shared workspace · version "+project.version+" · saved on this computer":"Shared server unavailable · editing paused"):(dirty?"Browser storage unavailable · export to preserve this project":"Offline workspace · version "+project.version+" · saved in this browser");
}
function error(e){message(e.message||String(e),true);console.error(e);}
function downloadText(text,name,type="application/json"){const a=document.createElement("a"),url=URL.createObjectURL(new Blob([text],{type}));a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),3000);}
function downloadable(){return {...project,layers:Array.from(layers.values(),x=>x.bundle)};}
async function openDB(){
    return new Promise((resolve,reject)=>{const req=indexedDB.open("tengwaross-survey-workspace-v1",1);req.onupgradeneeded=()=>req.result.createObjectStore("projects");req.onsuccess=()=>resolve(req.result);req.onerror=()=>reject(req.error);});
}
async function dbGet(){return new Promise((resolve,reject)=>{const req=db.transaction("projects").objectStore("projects").get(storageKey);req.onsuccess=()=>resolve(req.result);req.onerror=()=>reject(req.error);});}
async function saveLocal(candidate,expectedVersion=null){
    if(!db)db=await openDB();
    return new Promise((resolve,reject)=>{
        const tx=db.transaction("projects","readwrite"),store=tx.objectStore("projects"),get=store.get(storageKey);
        let result=candidate,failure=null;
        get.onsuccess=()=>{
            const current=get.result;
            if(expectedVersion!==null&&current&&current.version!==expectedVersion){
                failure=new Error("Another offline tab saved a newer version. Your draft is retained; review the current project before retrying.");failure.current=current;tx.abort();return;
            }
            if(expectedVersion===null&&current){result=current;return;}
            store.put(candidate,storageKey);
        };
        tx.oncomplete=()=>resolve(result);
        tx.onabort=()=>reject(failure||tx.error||new Error("Browser persistence failed"));
        tx.onerror=()=>reject(failure||tx.error||new Error("Browser persistence failed"));
    });
}
async function applyLocal(saved){
    for(const b of saved.layers)await ensureLayer(b);
    const ids=new Set(saved.layers.map(x=>x.source.id));
    for(const [id,l] of layers)if(!ids.has(id)){if(l.group)world.remove(l.group);layers.delete(id);}
    project=saved;
    if(active&&!layers.has(active.id))focusLayer([...layers.keys()][0]);
    else{drawLayerList();syncNotes();updateSync();}
}
async function persist(candidate=downloadable(),expectedVersion=null){
    if(shared)return;
    try{const saved=await saveLocal(candidate,expectedVersion);dirty=false;await applyLocal(saved);updateSync();}
    catch(e){
        if(e.current){await applyLocal(e.current);conflict=true;$("rebaseNote").hidden=!draft;snapshot();}
        else{dirty=true;updateSync();}
        throw e;
    }
}
function validNotes(notes,ids){
    if(!Array.isArray(notes)||notes.length>10000)throw Error("Invalid annotation list");
    const seen=new Set();
    for(const a of notes){
        if(!a||!/^[A-Za-z0-9_-]{8,80}$/.test(a.id)||seen.has(a.id)||!ids.has(a.layer_id))throw Error("Invalid annotation/source identity");
        seen.add(a.id);
        if(!Array.isArray(a.position_enu_m)||a.position_enu_m.length!==3||a.position_enu_m.some(v=>!finite(v)||Math.abs(v)>1000000))throw Error("Invalid annotation coordinates");
        for(const [key,max] of [["label",100],["text",4000],["created_utc",40],["updated_utc",40]])if(typeof a[key]!=="string"||a[key].length>max)throw Error("Invalid annotation "+key);
        if(!a.label.trim())throw Error("Annotation label is empty");
    }
}
async function validateLayer(b){
    if(!b||b.schema!=="survey-layer-v1"||typeof b.model_text!=="string"||typeof b.manifest_text!=="string")throw Error("Import a completed survey layer or exported project");
    const s=b.source||{};
    if(await hash(b.model_text)!==s.model_sha256||await hash(b.manifest_text)!==s.manifest_sha256||s.id!==s.model_sha256+"."+s.manifest_sha256)throw Error("Model or manifest SHA-256 mismatch");
    const m=JSON.parse(b.model_text),manifest=JSON.parse(b.manifest_text);
    const provenance=manifest.workspace_export||{};
    const equal=(a,b)=>JSON.stringify(a,(_,v)=>v&&typeof v==="object"&&!Array.isArray(v)?Object.keys(v).sort().reduce((o,k)=>(o[k]=v[k],o),{}):v)===JSON.stringify(b,(_,v)=>v&&typeof v==="object"&&!Array.isArray(v)?Object.keys(v).sort().reduce((o,k)=>(o[k]=v[k],o),{}):v);
    if(!equal(s.image_sha256,provenance.preview_sha256)||!equal(b.info,provenance.viewer_info))throw Error("Preview digests or display metadata differ from the bound manifest");
    if(s.result_id!==(manifest.result_id||manifest.survey_id||m.result_id||"survey")||!equal(s.origin,m.origin)||s.simulation!==manifest.simulation)throw Error("Source metadata differs from the model/manifest");
    if(s.upstream_manifest_sha256!==provenance.upstream_manifest_sha256||s.dataset_manifest_sha256!==provenance.dataset_manifest_sha256)throw Error("Upstream manifest identity mismatch");
    if(b.basemap){
        if(await hash(b.basemap.url)!==provenance.basemap_image_sha256||!equal(b.basemap.bounds,provenance.basemap_bounds)||b.basemap.context!==provenance.basemap_context)throw Error("Locator data differs from the bound manifest");
    }else if(provenance.basemap_image_sha256)throw Error("Bound locator is absent");
    if(m.schema!=="survey3d-model-v1"||manifest.status!=="complete")throw Error("Only completed static survey models can be opened");
    if(manifest.hashes?.["model.json"]&&manifest.hashes["model.json"]!==s.model_sha256)throw Error("Manifest binds a different model");
    if(!finite(m.origin?.lat)||Math.abs(m.origin.lat)>90||!finite(m.origin?.lon)||Math.abs(m.origin.lon)>180)throw Error("Missing geographic origin");
    if(!Array.isArray(m.vertices)||m.vertices.length<1||m.vertices.length>1000000||!Array.isArray(m.cameras)||m.cameras.length<1||m.cameras.length>5000)throw Error("Invalid geometry or source cameras");
    if(m.vertices.some(v=>!Array.isArray(v)||v.length!==3||v.some(n=>!finite(n)||Math.abs(n)>1000000)))throw Error("Invalid local coordinates");
    if(!Array.isArray(m.faces)||m.faces.length>2000000||m.faces.some(f=>!Array.isArray(f)||f.length!==3||f.some(i=>!Number.isInteger(i)||i<0||i>=m.vertices.length)))throw Error("Invalid mesh indices");
    for(const [key,n] of [["images",m.cameras.length],["mesh_vertices",m.vertices.length],["mesh_faces",m.faces.length]])if(manifest.counts?.[key]!=null&&manifest.counts[key]!==n)throw Error("Manifest count differs from source");
    for(const c of m.cameras){
        if(["x","y","z"].some(k=>!finite(c[k])))throw Error("Invalid recorded camera position");
        const uri=b.images?.[c.image],expected=s.image_sha256?.[c.image];
        if(typeof uri!=="string"||!/^data:image\/(jpeg|png|webp);base64,/.test(uri)||!/^[a-f0-9]{64}$/.test(expected||""))throw Error("Source preview must be embedded and hashed");
        const raw=Uint8Array.from(atob(uri.slice(uri.indexOf(",")+1)),x=>x.charCodeAt(0));
        if(await hash(raw)!==expected)throw Error("Source image SHA-256 mismatch");
    }
    return {bundle:b,model:m,manifest,info:manifest.workspace_export.viewer_info,id:s.id,group:null,visible:false};
}
async function ensureLayer(bundle){
    const id=bundle.source?.id;
    if(layers.has(id))return layers.get(id);
    const layer=await validateLayer(bundle);layers.set(layer.id,layer);return layer;
}
function geoFrame(origin,hae=0){
    const lat=origin.lat*Math.PI/180,lon=origin.lon*Math.PI/180,s=Math.sin(lat),c=Math.cos(lat),sl=Math.sin(lon),cl=Math.cos(lon);
    const N=6378137/Math.sqrt(1-0.00669437999014*s*s);
    return {p:new THREE.Vector3((N+hae)*c*cl,(N+hae)*c*sl,(N*(1-0.00669437999014)+hae)*s),
        axes:[new THREE.Vector3(-sl,cl,0),new THREE.Vector3(c*cl,c*sl,s),new THREE.Vector3(s*cl,s*sl,-c)]};
}
function reframe(){
    if(!active)return;
    for(const l of layers.values()){
        if(!l.group)continue;
        const absolute=finite(l.model.origin.hae)&&finite(active.model.origin.hae);
        const base=geoFrame(active.model.origin,absolute?active.model.origin.hae:0),own=geoFrame(l.model.origin,absolute?l.model.origin.hae:0);
        const columns=own.axes.map(a=>new THREE.Vector3(...base.axes.map(b=>a.dot(b))));
        const pos=own.p.sub(base.p),p=new THREE.Vector3(...base.axes.map(a=>pos.dot(a)));
        l.group.matrix.makeBasis(...columns);l.group.matrix.setPosition(p);l.group.matrixAutoUpdate=false;
        l.group.visible=l.visible&&!live.hideStatic();
    }
}
let renderer;
try{renderer=new THREE.WebGLRenderer({antialias:true,alpha:true,powerPreference:"low-power"});}
catch(e){$("error").style.display="block";$("error").textContent="3D rendering is unavailable. "+e.message;throw e;}
renderer.setPixelRatio(Math.min(devicePixelRatio,2));renderer.outputColorSpace=THREE.SRGBColorSpace;renderer.setClearColor(0x0d1720,0);
renderer.xr.enabled=true;renderer.xr.setReferenceSpaceType("local-floor");
$("view").appendChild(renderer.domElement);renderer.domElement.tabIndex=0;renderer.domElement.setAttribute("aria-label","Interactive image-derived 3D survey surface");
const scene=new THREE.Scene(),world=new THREE.Group(),camera=new THREE.PerspectiveCamera(44,1,.05,100000);scene.add(world);
scene.add(new THREE.AmbientLight(0xffffff,1.9));const light=new THREE.DirectionalLight(0xfff8e8,1.8);light.position.set(-80,140,60);scene.add(light);
const selectedMat=new THREE.MeshBasicMaterial({color:0xffd480}),camMat=new THREE.MeshBasicMaterial({color:0x6bccbd});
function construct(l){
    if(l.group)return;
    const M=l.model,C=M.cameras;
    l.group=new THREE.Group();world.add(l.group);
    const geo=new THREE.BufferGeometry(),verts=new Float32Array(M.vertices.length*3),colors=new Float32Array(M.vertices.length*3);
    const col=new THREE.Color();
    for(let i=0;i<M.vertices.length;i++){const p=M.vertices[i];verts.set([p[0],p[2],-p[1]],i*3);const rgb=M.colors?.[i]||[134,180,163];col.setRGB(rgb[0]/255,rgb[1]/255,rgb[2]/255,THREE.SRGBColorSpace);colors.set([col.r,col.g,col.b],i*3);}
    geo.setAttribute("position",new THREE.BufferAttribute(verts,3));geo.setAttribute("color",new THREE.BufferAttribute(colors,3));
    if(M.faces.length)geo.setIndex(M.faces.flat());geo.computeVertexNormals();geo.computeBoundingBox();
    l.geo=geo;l.box=geo.boundingBox;l.size=l.box.getSize(new THREE.Vector3());l.center=l.box.getCenter(new THREE.Vector3());l.span=Math.max(l.size.x,l.size.z,8);
    l.surface=new THREE.Mesh(geo,new THREE.MeshStandardMaterial({vertexColors:true,roughness:.96,metalness:0,side:THREE.DoubleSide}));l.surface.visible=!!M.faces.length;l.surface.userData.layer=l.id;l.group.add(l.surface);
    l.cloud=new THREE.Points(geo,new THREE.PointsMaterial({vertexColors:true,size:Math.max(.11,l.span/340),sizeAttenuation:true}));l.cloud.visible=!l.surface.visible;l.group.add(l.cloud);
    const gridSize=Math.ceil(l.span*1.35/10)*10,grid=new THREE.GridHelper(gridSize,Math.min(200,Math.max(10,Math.round(gridSize/5))),0x547075,0x2e454e);grid.position.set(l.center.x,l.box.min.y-.6,l.center.z);l.group.add(grid);
    const b=l.box;const pts=[[b.min.x,b.min.z],[b.max.x,b.min.z],[b.max.x,b.max.z],[b.min.x,b.max.z],[b.min.x,b.min.z]].map(p=>new THREE.Vector3(p[0],b.min.y-.35,p[1]));
    l.group.add(new THREE.Line(new THREE.BufferGeometry().setFromPoints(pts),new THREE.LineBasicMaterial({color:0x64d9bd,transparent:true,opacity:.7})));
    l.flight=new THREE.Group();l.group.add(l.flight);l.pickables=[];const cg=new THREE.OctahedronGeometry(Math.max(.38,l.span/145),0);
    for(let i=0;i<C.length;i++){const c=C[i],mark=new THREE.Mesh(cg,camMat);mark.position.set(c.x,c.z,-c.y);mark.userData={kind:"camera",index:i,layer:l.id};l.flight.add(mark);l.pickables.push(mark);}
    if(C.length>1)l.flight.add(new THREE.Line(new THREE.BufferGeometry().setFromPoints(C.map(c=>new THREE.Vector3(c.x,c.z,-c.y))),new THREE.LineBasicMaterial({color:0x4c958c,transparent:true,opacity:.65})));
    l.rayLine=new THREE.Line(new THREE.BufferGeometry(),new THREE.LineDashedMaterial({color:0xffd480,dashSize:1,gapSize:1,transparent:true,opacity:.65}));l.flight.add(l.rayLine);
    l.fullBox=l.box.clone();for(const c of C)l.fullBox.expandByPoint(new THREE.Vector3(c.x,c.z,-c.y));
    l.notes=new THREE.Group();l.group.add(l.notes);l.notePickables=[];
}
function fitRadius(bounds){const s=bounds.getSize(new THREE.Vector3()),half=s.length()/2,fov=Math.min(camera.fov*Math.PI/180,2*Math.atan(Math.tan(camera.fov*Math.PI/360)*camera.aspect));return half/Math.sin(fov/2)*1.08;}
function updateCam(){if(!active||xrActive)return;camera.position.set(target.x+radius*Math.sin(phi)*Math.sin(theta),target.y+radius*Math.cos(phi),target.z+radius*Math.sin(phi)*Math.cos(theta));camera.lookAt(target);camera.updateMatrixWorld();render();}
function displayBounds(){return live.active()&&live.bounds()||active?.fullBox;}
function home(){const bounds=displayBounds();if(!bounds)return;theta=.78;phi=.92;target.copy(bounds.getCenter(new THREE.Vector3()));radius=fitRadius(bounds);updateCam();}
function fitLiveScene(){if(xrActive){placeTable();live.onXR();}else home();}
function locateLivePoint(point,bounds){
    if(xrActive)return;
    target.copy(point);
    radius=Math.min(radius,Math.max(10,fitRadius(bounds||active.fullBox)*.42));
    updateCam();
}
function resize(){if(xrActive)return;const r=$("view").getBoundingClientRect();renderer.setSize(r.width,r.height);camera.aspect=r.width/r.height;camera.updateProjectionMatrix();updateCam();}
new ResizeObserver(resize).observe($("view"));
function screenshotPoint(){
    if(!active)return null;
    let best=0,dist=Infinity;const vertices=active.model.vertices;
    for(let i=0;i<vertices.length;i+=Math.max(1,Math.floor(vertices.length/1500))){const v=vertices[i],d=(v[0]-active.center.x)**2+(-v[1]-active.center.z)**2;if(d<dist){dist=d;best=i;}}
    const p=vertices[best],v=new THREE.Vector3(p[0],p[2],-p[1]);active.group.localToWorld(v);v.project(camera);
    const r=renderer.domElement.getBoundingClientRect();return {x:r.left+(v.x+1)*r.width/2,y:r.top+(1-v.y)*r.height/2,enu:p};
}
function snapshot(){
    if(!active)return;
    const gl=renderer.getContext(),dbg=gl.getExtension("WEBGL_debug_renderer_info");
    window.SURVEY_VIEW={ready,selected,activeLayer:active.id,view:{theta,phi,radius,target:target.toArray()},surface:active.surface.visible,points:active.cloud.visible,cameras:active.flight.visible,
        frames:active.model.cameras.length,vertices:active.model.vertices.length,faces:active.model.faces.length,renderCount,
        layers:Array.from(layers.values(),l=>({id:l.id,result_id:l.bundle.source.result_id,visible:l.visible,origin:l.model.origin,model_sha256:l.bundle.source.model_sha256,manifest_sha256:l.bundle.source.manifest_sha256})),
        annotations:project.annotations,selectedNote,draft:!!draft,conflict,projectVersion:project.version,shared,connected,dirty,scene:scene.uuid,geometry:active.geo.uuid,live:live.inspect(),
        surfaceProbe:xrActive?null:screenshotPoint(),
        xr:{supported:xrSupported,active:xrActive,frames:xrFrames,views:xrViews,starts:xrStarts,ends:xrEnds,pose:xrPose,referenceSpace:"local-floor",tableScale:world.scale.x,liveFrame:xrLiveFrame},
        renderer:{version:THREE.REVISION,context:gl.constructor.name,name:dbg?gl.getParameter(dbg.UNMASKED_RENDERER_WEBGL):"unexposed",width:renderer.domElement.width,height:renderer.domElement.height,calls:renderer.info.render.calls,triangles:renderer.info.render.triangles,points:renderer.info.render.points}};
}
function render(){
    if(!active)return;renderer.render(scene,camera);renderCount++;
    if(!xrActive){const a=target.clone().project(camera),b=target.clone().add(new THREE.Vector3(0,0,-10)).project(camera);document.querySelector(".north svg").style.transform="rotate("+Math.atan2((b.x-a.x)*renderer.domElement.width,(b.y-a.y)*renderer.domElement.height)*180/Math.PI+"deg)";}
    snapshot();
}
function drawLayerList(){
    $("layers").replaceChildren();
    for(const l of layers.values()){
        const row=document.createElement("div");row.className="layerrow";
        const visible=document.createElement("input");visible.type="checkbox";visible.checked=l.visible;visible.setAttribute("aria-label","Show "+l.bundle.source.result_id);
        visible.onchange=()=>{construct(l);l.visible=visible.checked;reframe();render();};
        const button=document.createElement("button");button.textContent=l.bundle.source.result_id;button.className=l===active?"active":"";button.dataset.layer=l.id;button.onclick=()=>focusLayer(l.id);
        const kind=document.createElement("span");kind.className="kind";kind.textContent=l.manifest.simulation===false?"REAL":"SIM";
        row.append(visible,button,kind);$("layers").append(row);
    }
}
function metadata(){
    const M=active.model,C=M.cameras,info=active.info,manifest=active.manifest;
    $("captureBadge").textContent=info.capture_label||"COMPLETED STATIC SURVEY";
    $("subtitle").textContent=info.name||"Image-derived surface and recorded source cameras";
    $("imageCount").textContent=compact(C.length);$("pointCount").textContent=compact(M.vertices.length);$("faceCount").textContent=compact(M.faces.length);
    $("accuracy").textContent=info.error_m!=null?fmt(info.error_m,3)+" m":"Unmeasured";$("accuracyLabel").textContent=manifest.lidar_report?"LiDAR residual · offset fit":info.error_label||"Surface check";$("accuracyLabel").title=info.error_label||"";
    $("method").textContent=info.method||M.source||"Photographic reconstruction";
    $("quality").textContent=info.quality||"";$("quality").style.whiteSpace="pre-line";
    $("origin").textContent="Origin "+fmt(M.origin.lat,6)+"°, "+fmt(M.origin.lon,6)+"°"+(finite(M.origin.hae)?" · "+fmt(M.origin.hae,1)+" m HAE":"");
    $("extent").textContent=fmt(active.size.x)+" m east–west · "+fmt(active.size.z)+" m north–south · "+fmt(active.size.y)+" m vertical extent.";
    $("frameNote").textContent="Focused at "+fmt(M.origin.lat,5)+"°, "+fmt(M.origin.lon,5)+"°. "+(M.origin.height_datum||"Local metres above survey origin")+". Cross-layer height alignment requires a common measured datum.";
    const s=active.bundle.source;
    $("identity").textContent="Result "+s.result_id+"\nModel SHA-256 "+s.model_sha256+"\nPortable manifest SHA-256 "+s.manifest_sha256+"\nUpstream reporting manifest SHA-256 "+s.upstream_manifest_sha256+(info.source_record_sha256?"\nRecorded capture SHA-256 "+info.source_record_sha256:"");$("identity").classList.add("identity");
    const report=manifest.lidar_report;
    document.querySelector(".status").textContent=report?compact(report.scope.smooth_cells)+" smooth cells · "+fmt(report.scope.share_of_surface*100,1)+"% of surface\nFitted offset removed · absolute height unmeasured":"Image-derived geometry\nCamera positions place the result in its geographic frame.";
    document.querySelector(".status").style.whiteSpace="pre-line";
    if(report){const primary=report.measurements?.[report.primary_measurement_id],stats=primary?.statistics||{},sel=primary?.selection||{};
        $("sourceScope").textContent="LiDAR comparison: smooth-surface subset after a fitted vertical datum offset. Primary median "+fmt(manifest.headline?.value_m,3)+" m; 95th percentile "+fmt(manifest.headline?.p95_abs_m,3)+" m. Absolute vertical accuracy was not measured. Residual-filtered and tilt-adjusted measurements remain separately labelled in the manifest.";
    }else $("sourceScope").textContent=manifest.simulation===false?"GPS tags provide geographic placement. Local height has no independently measured absolute datum.":"Synthetic capture and synthetic reference surface; the reported error applies to this simulated survey.";
}
function focusLayer(id){
    const next=layers.get(id);if(!next)return;closeDraft();active=next;construct(active);
    for(const l of layers.values())l.visible=l===active;
    reframe();selected=0;metadata();drawLayerList();buildFilm();prepareMap();syncNotes();select(0,false);
    $("surface").setAttribute("aria-pressed",active.surface.visible);$("points").setAttribute("aria-pressed",active.cloud.visible);$("cameras").setAttribute("aria-pressed",active.flight.visible);
    $("surface").disabled=!active.model.faces.length;
    if(xrActive)placeTable();else home();
    updateXRHeader();render();
}

const map=$("map"),mc=map.getContext("2d");
function prepareMap(){
    const b=active.box,C=active.model.cameras;
    const minE=Math.min(b.min.x,...C.map(c=>c.x)),maxE=Math.max(b.max.x,...C.map(c=>c.x)),minN=Math.min(-b.max.z,...C.map(c=>c.y)),maxN=Math.max(-b.min.z,...C.map(c=>c.y));
    mapBounds={minE,maxE,minN,maxN,span:Math.max(maxE-minE,maxN-minN,1)*1.2,center:[(minE+maxE)/2,(minN+maxN)/2]};
    baseImage=null;
    if(active.bundle.basemap?.url){baseImage=new Image();baseImage.onload=drawMap;baseImage.src=active.bundle.basemap.url;}
    drawMap();
}
function xy(x,y){const b=mapBounds;return [map.width/2+(x-b.center[0])/b.span*(map.height-26),map.height/2-(y-b.center[1])/b.span*(map.height-26)];}
function drawMap(){
    if(!active||!mapBounds)return;
    const b=active.box,C=active.model.cameras,m=mapBounds;
    mc.fillStyle="#0b1720";mc.fillRect(0,0,map.width,map.height);
    if(baseImage?.complete&&baseImage.naturalWidth&&active.bundle.basemap.bounds){const s=active.bundle.basemap.bounds,p1=xy(s[0],s[3]),p2=xy(s[2],s[1]);mc.globalAlpha=.65;mc.drawImage(baseImage,p1[0],p1[1],p2[0]-p1[0],p2[1]-p1[1]);mc.globalAlpha=1;}
    mc.strokeStyle="#223742";mc.lineWidth=1;const step=10;
    for(let e=Math.floor(m.minE/step)*step;e<m.maxE+step;e+=step){const a=xy(e,m.minN-m.span),b=xy(e,m.maxN+m.span);mc.beginPath();mc.moveTo(...a);mc.lineTo(...b);mc.stroke();}
    for(let n=Math.floor(m.minN/step)*step;n<m.maxN+step;n+=step){const a=xy(m.minE-m.span,n),b=xy(m.maxE+m.span,n);mc.beginPath();mc.moveTo(...a);mc.lineTo(...b);mc.stroke();}
    const a=xy(b.min.x,-b.min.z),z=xy(b.max.x,-b.max.z);mc.fillStyle="#64d9bd15";mc.strokeStyle="#64d9bd";mc.lineWidth=2;mc.fillRect(a[0],a[1],z[0]-a[0],z[1]-a[1]);mc.strokeRect(a[0],a[1],z[0]-a[0],z[1]-a[1]);
    if(C.length){mc.strokeStyle="#7d9ca1";mc.lineWidth=1.5;mc.beginPath();C.forEach((c,i)=>{const p=xy(c.x,c.y);i?mc.lineTo(...p):mc.moveTo(...p);});mc.stroke();
        for(const c of C){const p=xy(c.x,c.y);mc.fillStyle="#7bc6b9";mc.fillRect(p[0]-1.5,p[1]-1.5,3,3);}
        const p=xy(C[selected].x,C[selected].y);mc.beginPath();mc.arc(p[0],p[1],6,0,Math.PI*2);mc.fillStyle="#ffd480";mc.fill();mc.strokeStyle="#0b1720";mc.lineWidth=2;mc.stroke();}
    for(const note of project.annotations.filter(a=>a.layer_id===active.id)){const p=xy(...note.position_enu_m);mc.fillStyle="#ffa78d";mc.fillRect(p[0]-4,p[1]-4,8,8);}
    mc.font="18px system-ui";mc.fillStyle="#c2d6d7";mc.fillText("N",map.width-30,28);mc.beginPath();mc.moveTo(map.width-23,36);mc.lineTo(map.width-23,58);mc.strokeStyle="#c2d6d7";mc.lineWidth=2;mc.stroke();
    mc.beginPath();mc.moveTo(map.width-29,43);mc.lineTo(map.width-23,35);mc.lineTo(map.width-17,43);mc.stroke();
    const metres=active.span>150?25:10,bar=metres/m.span*(map.height-26);mc.beginPath();mc.moveTo(20,map.height-23);mc.lineTo(20+bar,map.height-23);mc.stroke();mc.font="16px system-ui";mc.fillText(metres+" m",20,map.height-33);
}
map.addEventListener("click",e=>{if(!active)return;const C=active.model.cameras,r=map.getBoundingClientRect(),x=(e.clientX-r.left)*map.width/r.width,y=(e.clientY-r.top)*map.height/r.height;let best=0,d=Infinity;C.forEach((c,i)=>{const p=xy(c.x,c.y),dd=(p[0]-x)**2+(p[1]-y)**2;if(dd<d){d=dd;best=i;}});select(best,true);});
let thumbs=[];
function imageOf(c){return active.bundle.images[c.image]||"";}
function buildFilm(){
    $("film").replaceChildren();thumbs=[];$("filmcaption").textContent=active.model.cameras.length+" recorded viewpoints";
    for(let i=0;i<active.model.cameras.length;i++){const c=active.model.cameras[i],b=document.createElement("button");b.className="thumb";b.setAttribute("aria-label","Photograph "+(i+1));b.setAttribute("aria-pressed","false");
        const im=document.createElement("img");im.src=imageOf(c);im.alt="Source photograph "+(i+1);im.loading=i<8?"eager":"lazy";
        const n=document.createElement("span");n.className="num";n.textContent=String(i+1).padStart(2,"0");b.append(im,n);b.onclick=()=>select(i,false);$("film").append(b);thumbs.push(b);}
}
function select(i,scroll){
    if(!active)return;const C=active.model.cameras;if(!C[i])return;selected=i;const c=C[i];
    $("photo").src=imageOf(c);$("photoTitle").textContent="Photograph "+String(i+1).padStart(2,"0")+" / "+C.length;
    $("photoTime").textContent=finite(c.t)?"Flight +"+fmt(c.t)+" s":"Time unavailable";$("photoTime").title="Elapsed seconds from the recorded flight capture start";
    const cameraSource=[c.camera_id,c.camera_frame].filter(Boolean).join(" · ");
    $("photoCameraSource").hidden=!cameraSource;
    $("photoCameraSource").textContent=cameraSource;
    $("photoCameraSource").title=[Number.isInteger(c.source_record_index)?"Source record "+c.source_record_index:"",c.image_sha256?"Source image SHA-256 "+c.image_sha256:""].filter(Boolean).join(" · ");
    $("camLat").textContent=fmt(c.lat,6)+"°";$("camLon").textContent=fmt(c.lon,6)+"°";$("camAlt").textContent=fmt(c.rel_alt??c.z)+" m";$("camLocal").textContent=fmt(c.x)+" / "+fmt(c.y)+" m";
    thumbs.forEach((b,j)=>b.setAttribute("aria-pressed",j===i));active.pickables.forEach((p,j)=>{p.material=j===i?selectedMat:camMat;p.scale.setScalar(j===i?1.75:1);});
    active.rayLine.geometry.dispose();active.rayLine.geometry=new THREE.BufferGeometry().setFromPoints([new THREE.Vector3(c.x,c.z,-c.y),new THREE.Vector3(c.x,active.box.min.y,-c.y)]);active.rayLine.computeLineDistances();
    if(scroll)thumbs[i].scrollIntoView({block:"nearest",inline:"nearest",behavior:"smooth"});
    if(xrActive)updateXRPhoto();drawMap();render();
}
function noteText(a){return a.label+"\n"+a.text+"\nENU "+a.position_enu_m.map(x=>fmt(x,2)).join(" / ")+" m";}
function syncNotes(){
    for(const l of layers.values()){
        if(!l.group)continue;
        for(const child of [...l.notes.children]){l.notes.remove(child);child.geometry?.dispose();child.material?.dispose();}
        l.notePickables=[];
        for(const a of project.annotations.filter(a=>a.layer_id===l.id)){
            const mark=new THREE.Mesh(new THREE.SphereGeometry(Math.max(.5,l.span/110),10,8),new THREE.MeshBasicMaterial({color:a.id===selectedNote?0xffe4a3:0xff9c7e,depthTest:false}));
            const p=a.position_enu_m;mark.position.set(p[0],p[2]+Math.max(.3,l.span/250),-p[1]);mark.renderOrder=5;mark.userData={kind:"annotation",id:a.id,layer:l.id};l.notes.add(mark);l.notePickables.push(mark);
        }
    }
    $("notes").replaceChildren();
    if(active){const notes=project.annotations.filter(a=>a.layer_id===active.id);$("noteCount").textContent=notes.length+" on this layer";
        for(const a of notes){const b=document.createElement("button");b.className="noteitem"+(a.id===selectedNote?" selected":"");b.textContent=a.label;b.dataset.note=a.id;const small=document.createElement("small");small.textContent="ENU "+a.position_enu_m.map(x=>fmt(x)).join(" / ")+" m";b.append(small);b.onclick=()=>inspectNote(a.id);$("notes").append(b);}}
    drawMap();render();
}
function closeDraft(){
    draft=null;selectedNote=null;conflict=false;annotateArmed=false;$("addNote").classList.remove("on");$("noteEditor").hidden=true;$("rebaseNote").hidden=true;
    if(typeof xrNote!=="undefined")xrNote.visible=false;
}
function showEditor(){
    $("noteEditor").hidden=false;$("noteLabel").value=draft.label;$("noteText").value=draft.text;$("deleteNote").hidden=!project.annotations.some(a=>a.id===draft.id);
    $("notePosition").textContent="Source "+layers.get(draft.layer_id).bundle.source.result_id+" · ENU "+draft.position_enu_m.map(x=>fmt(x,2)).join(" / ")+" m · editing version "+editVersion;
    $("rebaseNote").hidden=true;$("noteEditor").scrollIntoView({block:"nearest"});
}
function beginNote(point){
    const now=new Date().toISOString();
    draft={id:uid(),layer_id:active.id,position_enu_m:point.map(x=>Math.round(x*1000)/1000),label:"",text:"",created_utc:now,updated_utc:now};selectedNote=null;editVersion=project.version;conflict=false;annotateArmed=false;$("addNote").classList.remove("on");showEditor();$("noteLabel").focus();message("Observation anchored to the reconstructed surface.");snapshot();
}
function inspectNote(id){
    const a=project.annotations.find(a=>a.id===id);if(!a)return;
    if(active.id!==a.layer_id)focusLayer(a.layer_id);
    selectedNote=id;draft=structuredClone(a);editVersion=project.version;conflict=false;showEditor();syncNotes();
    updateTextPanel(xrNote,noteText(a));xrNote.visible=xrActive;message("Selected annotation: "+a.label);render();
}
async function request(path,method,body,version=project.version){
    const response=await apiFetch(path,{method,cache:"no-store",headers:{"Content-Type":"application/json","If-Match":'"'+version+'"'},body:JSON.stringify(body)});
    const payload=await response.json();
    if(response.status===409){await applyState(payload.current);conflict=true;$("rebaseNote").hidden=false;snapshot();throw Error("Another client saved a newer version. Your draft is retained. Review current state, then choose “Use current version” to retry.");}
    if(!response.ok)throw Error(payload.error||"Workspace write failed");
    return payload;
}
async function writeNotes(notes,version){
    validNotes(notes,new Set(layers.keys()));
    if(shared){if(!connected)throw Error("Reconnect to the shared server before saving");const state=await request("/api/annotations","PUT",{annotations:notes},version);await applyState(state);}
    else{if(version!==project.version){conflict=true;$("rebaseNote").hidden=false;throw Error("Project changed while editing. Review it and choose “Use current version”.");}await persist({...downloadable(),annotations:notes,version:version+1},version);syncNotes();}
}
$("addNote").onclick=()=>{if(!active)return;if(shared&&!connected)return message("Shared server is unavailable; editing is paused.",true);annotateArmed=!annotateArmed;$("addNote").classList.toggle("on",annotateArmed);message(annotateArmed?"Click the reconstructed surface to anchor an observation.":"Surface annotation cancelled.");snapshot();};
$("noteEditor").onsubmit=async e=>{
    e.preventDefault();if(!draft||saving)return;
    const label=$("noteLabel").value.trim();if(!label)return;
    saving=true;$("saveNote").disabled=true;
    try{const a={...draft,label,text:$("noteText").value,updated_utc:new Date().toISOString()},notes=project.annotations.filter(n=>n.id!==a.id);notes.push(a);await writeNotes(notes,editVersion);selectedNote=a.id;draft=structuredClone(a);editVersion=project.version;conflict=false;showEditor();syncNotes();message("Annotation saved at project version "+project.version+".");}
    catch(e){error(e);}finally{saving=false;$("saveNote").disabled=false;}
};
$("deleteNote").onclick=async()=>{if(!draft||saving)return;try{await writeNotes(project.annotations.filter(a=>a.id!==draft.id),editVersion);closeDraft();syncNotes();message("Annotation deleted at version "+project.version+".");}catch(e){error(e);}};
$("cancelNote").onclick=()=>{closeDraft();syncNotes();};
$("rebaseNote").onclick=()=>{editVersion=project.version;conflict=false;$("rebaseNote").hidden=true;$("notePosition").textContent+=" · current version "+editVersion+" selected";message("Draft retained. Review and save to write version "+editVersion+".");snapshot();};
async function applyState(state){
    if(state.schema!=="survey-workspace-state-v1"||!Number.isInteger(state.version)||!Array.isArray(state.layers)||state.project_id!==embedded.project_id)throw Error("Invalid server state or wrong project identity");
    if(state.version<project.version)return;
    for(const source of state.layers){if(!layers.has(source.id)){const r=await apiFetch("/api/layers/"+encodeURIComponent(source.id),{cache:"no-store"});if(!r.ok)throw Error("Shared layer unavailable");await ensureLayer(await r.json());}}
    if(state.version<project.version)return;
    validNotes(state.annotations,new Set(state.layers.map(x=>x.id)));
    project={...project,project_id:state.project_id,name:state.name,version:state.version,annotations:state.annotations};
    connected=true;drawLayerList();syncNotes();updateSync();
}
async function poll(){
    if(!shared||polling||saving||live.waitingForAccess())return;polling=true;
    try{const response=await apiFetch("/api/state",{cache:"no-store"});if(!response.ok)throw Error("Shared server unavailable");const state=await response.json();
        if(state.version!==project.version||!connected)await applyState(state);
        if(!active&&layers.size){focusLayer([...layers.keys()][0]);ready=true;live.render();fitLiveScene();}
        connected=true;updateSync();}
    catch(e){connected=false;updateSync();snapshot();}
    finally{polling=false;}
}
async function importBundle(bundle){
    const incoming=bundle.schema==="survey-layer-v1"?[bundle]:bundle.schema==="survey-workspace-v1"?bundle.layers:null;
    if(!incoming||incoming.length<1||incoming.length>8)throw Error("Import a survey-layer-v1 bundle or exported survey-workspace-v1 project");
    const staged=[];
    for(const b of incoming){const checked=await validateLayer(b);staged.push(layers.get(checked.id)||checked);}
    const ids=new Set([...layers.keys(),...staged.map(x=>x.id)]);if(ids.size>8)throw Error("A workspace supports eight completed survey layers");
    const notes=bundle.schema==="survey-workspace-v1"?bundle.annotations:[];validNotes(notes,ids);
    if(shared){const state=await request("/api/import","POST",{bundle});for(const l of staged)layers.set(l.id,l);await applyState(state);}
    else{
        const merged=new Map(project.annotations.map(a=>[a.id,a]));
        for(const a of notes){if(merged.has(a.id)&&JSON.stringify(merged.get(a.id))!==JSON.stringify(a))throw Error("An imported annotation conflicts with an existing identity");merged.set(a.id,a);}
        const all=new Map(layers);for(const l of staged)all.set(l.id,l);
        await persist({...project,layers:[...all.values()].map(l=>l.bundle),annotations:[...merged.values()],version:project.version+1},project.version);
    }
    focusLayer(staged[0].id);message("Imported "+staged.length+" source-verified survey layer"+(staged.length===1?"":"s")+".");
}
$("importProject").onclick=()=>$("projectFile").click();
$("projectFile").onchange=async e=>{const f=e.target.files?.[0];if(!f)return;try{if(f.size>160*1024*1024)throw Error("Project exceeds 160 MiB import limit");message("Verifying source and image digests…");await importBundle(JSON.parse(await f.text()));}catch(e){error(e);}finally{e.target.value="";}};
$("exportProject").onclick=()=>{if(active)downloadText(JSON.stringify(downloadable()),"survey-workspace.project.json");};
$("downloadModel").onclick=()=>{if(active)downloadText(active.bundle.model_text,"survey-model.json");};
$("downloadManifest").onclick=()=>{if(active)downloadText(active.bundle.manifest_text,"survey-manifest.json");};
$("home").onclick=home;
$("top").onclick=()=>{const b=displayBounds();if(!b||xrActive)return;const size=b.getSize(new THREE.Vector3());theta=0;phi=.003;target.copy(b.getCenter(new THREE.Vector3()));radius=Math.max(size.x/Math.max(camera.aspect,.2),size.z)/(2*Math.tan(camera.fov*Math.PI/360))*1.15;updateCam();};
$("fit").onclick=fitLiveScene;
$("surface").onclick=()=>{if(!active)return;active.surface.visible=!active.surface.visible;$("surface").setAttribute("aria-pressed",active.surface.visible);render();};
$("points").onclick=()=>{if(!active)return;active.cloud.visible=!active.cloud.visible;$("points").setAttribute("aria-pressed",active.cloud.visible);render();};
$("cameras").onclick=()=>{if(!active)return;active.flight.visible=!active.flight.visible;$("cameras").setAttribute("aria-pressed",active.flight.visible);render();};
const canvas=renderer.domElement;
canvas.addEventListener("contextmenu",e=>e.preventDefault());
canvas.addEventListener("pointerdown",e=>{if(xrActive||!active)return;drag={x:e.clientX,y:e.clientY,pan:e.button===2||e.shiftKey};mouseMoved=0;canvas.setPointerCapture(e.pointerId);});
canvas.addEventListener("pointermove",e=>{if(!drag||xrActive)return;const dx=e.clientX-drag.x,dy=e.clientY-drag.y;mouseMoved+=Math.abs(dx)+Math.abs(dy);if(drag.pan){const scale=radius/canvas.clientHeight*.75,right=new THREE.Vector3().setFromMatrixColumn(camera.matrixWorld,0),up=new THREE.Vector3().setFromMatrixColumn(camera.matrixWorld,1);target.addScaledVector(right,-dx*scale).addScaledVector(up,dy*scale);}else{theta-=dx*.006;phi=Math.max(.003,Math.min(Math.PI*.485,phi-dy*.006));}drag.x=e.clientX;drag.y=e.clientY;updateCam();});
canvas.addEventListener("pointerup",e=>{
    if(drag&&mouseMoved<5&&!xrActive){const r=canvas.getBoundingClientRect(),rc=new THREE.Raycaster();rc.setFromCamera(new THREE.Vector2((e.clientX-r.left)/r.width*2-1,-(e.clientY-r.top)/r.height*2+1),camera);
        if(annotateArmed){const hit=rc.intersectObject(active.surface)[0];if(hit){const p=active.group.worldToLocal(hit.point.clone());beginNote([p.x,-p.z,p.y]);}else message("Choose a point on the reconstructed mesh.");}
        else {
            const recorded=live.hideStatic()?[]:[...active.notePickables,...(active.flight.visible?active.pickables:[])];
            const hit=rc.intersectObjects([...live.pickables(),...recorded])[0];
            if(hit){const u=hit.object.userData;if(u.live)live.selectMarker(u);else if(u.kind==="annotation")inspectNote(u.id);else select(u.index,true);}
        }
    }drag=null;
});
canvas.addEventListener("pointercancel",()=>drag=null);
canvas.addEventListener("wheel",e=>{if(!active||xrActive)return;e.preventDefault();const span=live.active()&&live.bounds()?.getSize(new THREE.Vector3()).length()||active.span;radius=Math.max(span*.08,Math.min(span*15,radius*Math.exp(e.deltaY*.001)));updateCam();},{passive:false});
canvas.addEventListener("keydown",e=>{if(!active||xrActive)return;if(e.key==="ArrowLeft")theta-=.1;else if(e.key==="ArrowRight")theta+=.1;else if(e.key==="ArrowUp")phi=Math.max(.003,phi-.08);else if(e.key==="ArrowDown")phi=Math.min(Math.PI*.485,phi+.08);else if(e.key==="+"||e.key==="=")radius*=.9;else if(e.key==="-")radius*=1.1;else if(e.key==="Home"){home();return;}else return;e.preventDefault();updateCam();});

const xrHUD=new THREE.Group();xrHUD.visible=false;scene.add(xrHUD);
function textPanel(text,width=1,height=.25){
    const mesh=new THREE.Mesh(new THREE.PlaneGeometry(width,height),new THREE.MeshBasicMaterial({transparent:false,side:THREE.DoubleSide,depthTest:false}));
    mesh.renderOrder=20;mesh.userData.panelSize=[width,height];updateTextPanel(mesh,text);xrHUD.add(mesh);return mesh;
}
function updateTextPanel(mesh,text){
    const [w,h]=mesh.userData.panelSize,c=document.createElement("canvas");c.width=1024;c.height=Math.round(1024*h/w);
    const ctx=c.getContext("2d");ctx.fillStyle="#12232e";ctx.fillRect(0,0,c.width,c.height);ctx.strokeStyle="#64d9bd";ctx.lineWidth=6;ctx.strokeRect(3,3,c.width-6,c.height-6);
    const font=Math.min(50,Math.floor(c.height/4.5));ctx.font=font+"px system-ui";ctx.fillStyle="#e7f4f2";let y=font+18;
    for(const paragraph of String(text).split("\n")){
        let line="";
        for(const word of paragraph.split(" ")){const next=line?line+" "+word:word;if(ctx.measureText(next).width>c.width-50&&line){ctx.fillText(line,25,y);y+=font*1.25;line=word;}else line=next;}
        ctx.fillText(line,25,y);y+=font*1.25;
        if(y>c.height)break;
    }
    mesh.material.map?.dispose();mesh.material.map=new THREE.CanvasTexture(c);mesh.material.map.colorSpace=THREE.SRGBColorSpace;mesh.material.needsUpdate=true;
}
const xrTitle=textPanel("Completed civilian survey",2,.34);xrTitle.position.set(0,2.1,-2.4);
const xrNote=textPanel("Select an observation",1.25,.45);xrNote.position.set(0,.64,-1.5);xrNote.visible=false;
const xrExit=textPanel("Exit XR",.42,.17);xrExit.position.set(.7,1.62,-1.35);xrExit.userData.action="exit";
const xrNext=textPanel("Next layer",.52,.17);xrNext.position.set(-.65,1.62,-1.35);xrNext.userData.action="next";
const xrPhoto=new THREE.Mesh(new THREE.PlaneGeometry(.92,.69),new THREE.MeshBasicMaterial({color:0xffffff,side:THREE.DoubleSide}));xrPhoto.position.set(1.65,1.38,-2);xrHUD.add(xrPhoto);
const xrPhotoLabel=textPanel("Source photograph",.92,.24);xrPhotoLabel.position.set(1.65,.91,-2);
const controllers=[];
function updateXRHeader(){
    if(!active)return;
    const scale=" · table scale 1:"+fmt(1/world.scale.x,0);
    if(live.active()){updateTextPanel(xrTitle,$("liveHudTitle").textContent+"\nSimulated live sensors"+scale);return;}
    updateTextPanel(xrTitle,active.bundle.source.result_id+"\n"+(active.manifest.simulation===false?"Real photographs":"Simulated photographs")+" · source mesh"+scale);
}
function updateXRPhoto(){
    xrLiveFrame=null;
    if(!active)return;const c=active.model.cameras[selected],expected=active.id,index=selected;
    new THREE.TextureLoader().load(imageOf(c),texture=>{
        if(active.id!==expected||selected!==index||live.active()){texture.dispose();return;}
        photoTexture?.dispose();photoTexture=texture;texture.colorSpace=THREE.SRGBColorSpace;xrPhoto.material.map=texture;xrPhoto.material.needsUpdate=true;
        updateTextPanel(xrPhotoLabel,"Photo "+(index+1)+" / "+active.model.cameras.length+"\n"+[c.camera_id,finite(c.t)?"Flight +"+fmt(c.t)+" s":"Recorded viewpoint"].filter(Boolean).join(" · "));if(xrActive)render();
    },undefined,()=>message("Source photograph could not be decoded.",true));
}
function showXRLiveFrame(image,label,time,frameId){
    if(!xrActive)return;
    xrLiveFrame=frameId;
    livePhotoTexture?.dispose();livePhotoTexture=new THREE.Texture(image);livePhotoTexture.colorSpace=THREE.SRGBColorSpace;livePhotoTexture.needsUpdate=true;
    xrPhoto.material.map=livePhotoTexture;xrPhoto.material.needsUpdate=true;
    updateTextPanel(xrPhotoLabel,label+"\n"+time);
}
function placeTable(){
    if(!active)return;
    const bounds=live.active()&&live.bounds()||active.box;
    xrNext.visible=!live.active();
    const center=bounds.getCenter(new THREE.Vector3()),size=bounds.getSize(new THREE.Vector3());
    const scale=2/Math.max(size.x,size.z,8);
    world.scale.setScalar(scale);world.position.set(-center.x*scale,1.05-bounds.min.y*scale,-2-center.z*scale);
    updateXRHeader();
    if(live.active())live.onXR();else updateXRPhoto();
}
for(let i=0;i<2;i++){
    const controller=renderer.xr.getController(i);controller.visible=false;
    const line=new THREE.Line(new THREE.BufferGeometry().setFromPoints([new THREE.Vector3(),new THREE.Vector3(0,0,-4)]),new THREE.LineBasicMaterial({color:0xffd480}));controller.add(line);scene.add(controller);controllers.push(controller);
    controller.addEventListener("select",()=>{
        if(!xrActive||!active)return;
        const rotation=new THREE.Matrix4().extractRotation(controller.matrixWorld),rc=new THREE.Raycaster();rc.ray.origin.setFromMatrixPosition(controller.matrixWorld);rc.ray.direction.set(0,0,-1).applyMatrix4(rotation).normalize();
        const recorded=live.hideStatic()?[]:[...active.notePickables,...(active.flight.visible?active.pickables:[])];
        const candidates=[xrExit,...(live.active()?[]:[xrNext]),...live.pickables(),...recorded];
        const hit=rc.intersectObjects(candidates)[0];if(!hit)return;
        const u=hit.object.userData;
        if(u.action==="exit")xrSession?.end();
        else if(u.action==="next"){const ids=[...layers.keys()];focusLayer(ids[(ids.indexOf(active.id)+1)%ids.length]);}
        else if(u.live)live.selectMarker(u);
        else if(u.kind==="annotation")inspectNote(u.id);
        else if(u.kind==="camera")select(u.index,false);
    });
}
renderer.setAnimationLoop((time,frame)=>{
    if(!xrActive||!frame)return;
    const pose=frame.getViewerPose(renderer.xr.getReferenceSpace());xrFrames++;xrViews=pose?.views?.length||0;
    if(pose){const p=pose.transform.position,q=pose.transform.orientation;xrPose={position:[p.x,p.y,p.z],orientation:[q.x,q.y,q.z,q.w]};}
    render();
});
async function enterXR(){
    if(xrSession){await xrSession.end();return;}
    if(!xrSupported)return;
    $("xr").disabled=true;
    try{
        const session=await navigator.xr.requestSession("immersive-vr",{requiredFeatures:["local-floor"]});
        xrSession=session;
        session.addEventListener("end",()=>{
            xrActive=false;xrSession=null;xrLiveFrame=null;xrEnds++;world.scale.setScalar(1);world.position.set(0,0,0);xrHUD.visible=false;controllers.forEach(c=>c.visible=false);
            $("xr").textContent="Enter XR";$("xr").disabled=false;$("xrStatus").textContent="XR session ended. Desktop view restored.";
            setTimeout(()=>{resize();updateCam();},0);
        },{once:true});
        placeTable();xrHUD.visible=true;controllers.forEach(c=>c.visible=true);
        camera.position.set(0,0,0);camera.rotation.set(0,0,0);camera.updateMatrixWorld();
        await renderer.xr.setSession(session);xrActive=true;xrStarts++;xrNext.visible=!live.active();live.onXR();
        $("xr").textContent="Exit XR";$("xr").disabled=false;
        $("xrStatus").textContent="Immersive session · same rendered scene · controller selects scene markers or Exit XR.";
        message("WebXR session active. The reconstructed site is displayed at table scale.");
    }catch(e){
        if(xrSession){try{await xrSession.end();}catch(_){}}
        xrSession=null;xrActive=false;world.scale.setScalar(1);world.position.set(0,0,0);xrHUD.visible=false;controllers.forEach(c=>c.visible=false);
        $("xr").disabled=false;$("xr").textContent="Enter XR";error(e);updateCam();
    }
}
$("xr").onclick=()=>{if(active)enterXR();};
async function checkXR(){
    try{xrSupported=!!navigator.xr&&await navigator.xr.isSessionSupported("immersive-vr");}
    catch(e){xrSupported=false;}
    $("xr").disabled=!xrSupported;$("xr").textContent=xrSupported?"Enter XR":"XR unavailable";
    $("xrStatus").textContent=xrSupported?"WebXR immersive session available. Same source geometry at table scale; controller selection.":"Desktop mode. XR needs an immersive-vr capable browser in a secure context. Headset qualification is separate.";
    snapshot();
}
const live=createLiveView({world,focusLayer,currentLayer:()=>active,layerById:id=>layers.get(id),reframe,redraw:render,fitScene:()=>{
    xrNext.visible=!live.active();fitLiveScene();
},locate:locateLivePoint,getXRActive:()=>xrActive,showXRFrame:showXRLiveFrame,restoreXRPhoto:updateXRPhoto});
async function boot(){
    try{
        if(embedded.schema!=="survey-workspace-v1"||!Array.isArray(embedded.layers))throw Error("Invalid embedded project");
        for(const bundle of embedded.layers)await ensureLayer(bundle);
        validNotes(project.annotations,new Set(layers.keys()));
        if(sharedRequested){
            shared=true;
            try{
                const r=await apiFetch("/api/state",{cache:"no-store",signal:AbortSignal.timeout(8000)});
                if(!r.ok)throw Error("Shared server unavailable");
                await applyState(await r.json());
            }catch(e){connected=false;if(layers.size)message("Shared server unavailable. The embedded survey remains viewable; writes are paused.",true);}
        }else{
            try{db=await openDB();const saved=await dbGet();if(saved&&saved.schema==="survey-workspace-v1"){
                const savedLayers=[];for(const b of saved.layers)savedLayers.push(await ensureLayer(b));
                validNotes(saved.annotations,new Set(savedLayers.map(x=>x.id)));project=saved;
            }}catch(e){dirty=true;message("Browser persistence unavailable. Export project preserves your work.",true);}
        }
        if(layers.size){focusLayer([...layers.keys()][0]);ready=true;resize();home();}
        updateSync();
        if(shared){live.start();setInterval(poll,1500);}
        await checkXR();
        if(!shared){try{await persist();}catch(e){message("Browser persistence unavailable. Export project preserves the loaded surveys.",true);}}
        snapshot();
    }catch(e){$("error").style.display="block";$("error").textContent="Workspace could not open: "+e.message;error(e);}
}
boot();
