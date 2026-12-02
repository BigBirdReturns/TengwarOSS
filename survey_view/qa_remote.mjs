// Independent-computer inspection client. Node 22+, installed Chrome, no npm runtime.
import {spawn} from "node:child_process";
import {mkdtemp,readFile,writeFile,mkdir,rm} from "node:fs/promises";
import {hostname,tmpdir} from "node:os";
import {join,resolve} from "node:path";
const args={};
for(let i=2;i<process.argv.length;i+=2)args[process.argv[i].replace(/^--/,"")]=process.argv[i+1];
if(!args.url||!args.out||!args["token-file"])throw Error("--url --out --token-file required");
const root=resolve(args.out);await mkdir(root,{recursive:true});
const token=(await readFile(args["token-file"],"utf8")).trim();
const profile=await mkdtemp(join(tmpdir(),"civilian-peer-browser-"));
const chrome=spawn(args.chrome||"/usr/bin/google-chrome",[
 "--headless=new","--remote-debugging-port=0","--user-data-dir="+profile,
 "--use-angle=swiftshader","--renderer-process-limit=1","--num-raster-threads=1",
 "--disable-background-networking","--no-first-run","--no-default-browser-check",
 "--window-size=1440,1000","about:blank"],{stdio:["ignore","ignore","pipe"]});
let diagnostics="";chrome.stderr.on("data",b=>{diagnostics=(diagnostics+b.toString()).slice(-12000)});
const delay=ms=>new Promise(r=>setTimeout(r,ms));
let socket,seq=0;
const waiting=new Map();
const send=(method,params={})=>new Promise((resolve,reject)=>{
 const id=++seq;
 const timeout=setTimeout(()=>{waiting.delete(id);reject(Error(method+" timed out"))},20000);
 waiting.set(id,{resolve:v=>{clearTimeout(timeout);resolve(v)},reject:e=>{clearTimeout(timeout);reject(e)}});
 socket.send(JSON.stringify({id,method,params}));
});
const evaluate=async expression=>{
 const r=await send("Runtime.evaluate",{expression,returnByValue:true,awaitPromise:true});
 if(r.exceptionDetails)throw Error(JSON.stringify(r.exceptionDetails));
 return r.result.value;
};
const snapshot=()=>evaluate("(()=>{const s=window.SURVEY_VIEW;return s?{ready:s.ready,projectVersion:s.projectVersion,shared:s.shared,connected:s.connected,annotations:s.annotations,layers:s.layers.map(x=>({id:x.id,result_id:x.result_id})),renderer:s.renderer,live:s.live,xr:s.xr}:null})()");
const result={schema:"tengwaross-independent-browser-v1",node:process.version,client:"separate receiving computer",hostname:hostname(),samples:[],page_errors:[]};
try{
 let port;
 for(let i=0;i<200;i++){
  try{port=Number((await readFile(join(profile,"DevToolsActivePort"),"utf8")).split("\n")[0]);if(port)break}catch{}
  if(chrome.exitCode!==null)throw Error("Chrome stopped: "+diagnostics);
  await delay(100);
 }
 if(!port)throw Error("Chrome debugger did not open: "+diagnostics);
 const page=await (await fetch("http://127.0.0.1:"+port+"/json/new?about:blank",{method:"PUT"})).json();
 socket=new WebSocket(page.webSocketDebuggerUrl);
 await new Promise((resolve,reject)=>{socket.onopen=resolve;socket.onerror=reject;});
 socket.onmessage=e=>{
  const data=JSON.parse(e.data);
  if(data.id&&waiting.has(data.id)){
   const w=waiting.get(data.id);waiting.delete(data.id);
   data.error?w.reject(Error(JSON.stringify(data.error))):w.resolve(data.result);
  }
  if(data.method==="Runtime.exceptionThrown")result.page_errors.push(data.params.exceptionDetails.text);
 };
 await send("Runtime.enable");await send("Page.enable");
 await send("Emulation.setDeviceMetricsOverride",{width:1440,height:1000,deviceScaleFactor:1,mobile:false});
 const url=new URL(args.url);url.pathname="/index.html";url.search="?shared=1";url.hash="token="+encodeURIComponent(token);
 await send("Page.navigate",{url:url.href});
 let state;
 for(let i=0;i<240;i++){
  state=await snapshot();
  if(state?.ready&&state.live?.connection==="online")break;
  await delay(500);
 }
 if(!state?.ready||state.live?.connection!=="online")throw Error("Shared live page failed to become ready");
 result.initial=state;result.samples.push({elapsed_s:0,state});
 result.browser=await send("Browser.getVersion");
 const screenshot=async name=>{const r=await send("Page.captureScreenshot",{format:"png"});await writeFile(join(root,name),Buffer.from(r.data,"base64"))};
 const surveyClick=async id=>evaluate("document.getElementById("+JSON.stringify(id)+").click()");
 async function waitUntil(expression, label, attempts=100){
   for(let i=0;i<attempts;i++){const value=await evaluate(expression);if(value)return value;await delay(150);}
   throw Error(label+" timed out");
 }
 await surveyClick("modeSurvey");
 await surveyClick("top");
 await surveyClick("addNote");
 const point=await waitUntil("window.SURVEY_VIEW?.surfaceProbe","active survey point");
 await send("Input.dispatchMouseEvent",{type:"mousePressed",x:point.x,y:point.y,button:"left",clickCount:1});
 await send("Input.dispatchMouseEvent",{type:"mouseReleased",x:point.x,y:point.y,button:"left",clickCount:1});
 await waitUntil("!document.getElementById('noteEditor').hidden","surface note editor");
 const text="An independent browser verified the shared survey surface.";
 await evaluate("(()=>{document.getElementById('noteLabel').value='Two-computer acceptance';document.getElementById('noteText').value="+JSON.stringify(text)+";document.getElementById('noteEditor').requestSubmit();})()");
 result.written_annotation=await waitUntil("window.SURVEY_VIEW.annotations.find(a=>a.label==='Two-computer acceptance')","annotation persistence");
 await screenshot("peer-annotation.png");
 await surveyClick("modeLive");
 await screenshot("peer-start.png");
 process.stdout.write(JSON.stringify({stage:"ready",session:state.live.session,layers:state.layers.length,renderer:state.renderer.name})+"\n");
 const started=Date.now(),duration=Number(args.seconds||70)*1000;
 while(Date.now()-started<duration){
  await delay(1800);
  state=await snapshot();
  result.samples.push({elapsed_s:(Date.now()-started)/1000,state});
 }
 result.final=state;
 await screenshot("peer-final.png");
 result.seen_offline=result.samples.some(s=>s.state?.live?.connection==="offline");
 result.reconnected=result.seen_offline&&result.final.live.connection==="online";
 result.same_session=result.initial.live.session===result.final.live.session;
 result.status=result.final.ready&&result.reconnected&&result.same_session&&result.final.live.findings===1&&result.final.annotations.some(a=>a.id===result.written_annotation.id)&&!result.page_errors.length?"passed":"failed";
 await writeFile(join(root,"PEER-BROWSER.json"),JSON.stringify(result,null,2)+"\n");
 process.stdout.write(JSON.stringify({stage:"complete",status:result.status,reconnected:result.reconnected,same_session:result.same_session,samples:result.samples.length,annotations:result.final.annotations.length,findings:result.final.live.findings})+"\n");
 if(result.status!=="passed")process.exitCode=1;
}catch(e){
 result.status="failed";result.error=String(e);result.diagnostics=diagnostics;
 await writeFile(join(root,"PEER-BROWSER.json"),JSON.stringify(result,null,2)+"\n");
 process.stderr.write(String(e)+"\n");process.exitCode=1;
}finally{
 if(socket)socket.close();
 chrome.kill("SIGTERM");
 await Promise.race([new Promise(r=>chrome.once("exit",r)),delay(3000)]);
 if(chrome.exitCode===null)chrome.kill("SIGKILL");
 await rm(profile,{recursive:true,force:true}).catch(()=>{});
}
