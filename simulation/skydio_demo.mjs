// Read only Skydio's documented unauthenticated demonstration websocket.
import {writeFile} from "node:fs/promises";
import {createHash} from "node:crypto";
const endpoint="wss://stream.skydio.com/data/demo";
const output=process.argv[2];
if(!output)throw Error("Provide an output receipt path");
const records=[];const lifecycle={opened:false,frames:0,frameTypes:[],closed:null};
let end;
const done=new Promise(resolve=>end=resolve);
const socket=new WebSocket(endpoint);
const started=Date.now();
const timer=setTimeout(()=>{socket.close();end("timeout")},20000);
socket.onopen=()=>{lifecycle.opened=true;};
socket.onmessage=async event=>{
  lifecycle.frames++;
  lifecycle.frameTypes.push(typeof event.data);
  const raw=typeof event.data==="string"?event.data:event.data instanceof Blob?await event.data.text():new TextDecoder().decode(event.data);
  let value;
  try{value=JSON.parse(raw)}catch{return;}
  const safe={};
  // Keep public demo telemetry needed to qualify the adapter; omit pilot/contact fields.
  for(const key of ["type","tm","serial","battery","speed","alt_above_launch","alt_msl","alt_agl","lat","lon","gps_satellites_used","roll","pitch","yaw"])
    if(Object.hasOwn(value,key))safe[key]=value[key];
  records.push({raw_sha256:createHash("sha256").update(raw).digest("hex"),message:safe});
  if(records.length>=10){socket.close();end("received");}
};
socket.onerror=e=>end("connection_error");
socket.onclose=e=>{lifecycle.closed={code:e.code,reason:e.reason};end(records.length?"closed_after_data":"closed_without_data");};
const reason=await done;
clearTimeout(timer);
try{socket.close()}catch{}
const record={schema:"tengwaross-skydio-public-demo-v1",source:endpoint,simulation:true,authentication:"none; official public demonstration stream",reason,lifecycle,elapsed_ms:Date.now()-started,received:records};
await writeFile(output,JSON.stringify(record,null,2)+"\n");
process.stdout.write(JSON.stringify({status:records.length?"received":"unavailable",count:records.length,reason,output})+"\n");
process.exitCode=records.length?0:2;
