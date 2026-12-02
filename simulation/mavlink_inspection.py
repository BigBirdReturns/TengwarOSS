"""Read unarmed native SITL telemetry from an isolated loopback test.

Only the pinned local simulator images listed below can be started. The reader
only negotiates telemetry and accepts no hardware endpoint parameter.
Install pymavlink==2.4.50 in the test environment.
"""
import argparse
import base64
import math
import hashlib
import json
import os
import subprocess
import time
import uuid
from pathlib import Path


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--family",choices=["px4","ardupilot","ardusub"],required=True)
    parser.add_argument("--out",required=True)
    parser.add_argument("--workspace-url", help="Optional loopback URL for live inspection observations")
    parser.add_argument("--token-file", help="Private workspace token file")
    args=parser.parse_args()
    from feed_workspace import WorkspaceFeed
    feed=WorkspaceFeed(args.workspace_url,args.token_file)
    from pymavlink import mavutil
    family=args.family
    image={"px4":"tengwaross-px4:v1.18.0","ardupilot":"tengwaross-ardupilot:Copter-4.7.3","ardusub":"tengwaross-ardusub:Sub-4.7.3"}[family]
    port={"px4":14550,"ardupilot":14661,"ardusub":14662}[family]
    expected_type={"px4":2,"ardupilot":2,"ardusub":12}[family]
    name="tengwaross-inspection-"+family+"-"+uuid.uuid4().hex[:8]
    link=mavutil.mavlink_connection("udpin:127.0.0.1:"+str(port),source_system=254)
    output=Path(args.out).resolve();output.parent.mkdir(parents=True,exist_ok=True)
    stream_params=output.with_suffix(".telemetry.parm")
    stream_params.write_text("SR0_POSITION 2\nSR0_EXTRA1 2\nSR0_EXTRA2 2\nSR0_EXT_STAT 1\n")
    command=["docker","run","--rm","--name",name,"--network","host","--cpus","1","-v",str(stream_params)+":/telemetry.parm:ro"]
    if family=="px4":
        command += ["-e","PX4_HOME_LAT=38.7880423","-e","PX4_HOME_LON=-99.9671803","-e","PX4_HOME_ALT=664.7",
            image,"timeout","60","/opt/px4/build/px4_sitl_default/bin/px4","-d","-w","/tmp/px4","/opt/px4/build/px4_sitl_default/etc"]
    else:
        executable="ardusub" if family=="ardusub" else "arducopter"
        params="sub.parm" if family=="ardusub" else "copter.parm"
        model="vectored" if family=="ardusub" else "quad"
        command += [image,"timeout","60","/opt/ardupilot/"+executable,
            "--model",model,"--speedup","1","--sysid",str(3 if family=="ardusub" else 2),
            "--home",("33.0,-97.1,0,0" if family=="ardusub" else "38.7880490,-99.9663744,663.8,0"),
            "--defaults","/opt/ardupilot/"+params+",/telemetry.parm","--serial0","udpclient:127.0.0.1:"+str(port)]
    output=Path(args.out).resolve();output.parent.mkdir(parents=True,exist_ok=True)
    records=[];heartbeats=[];bad_data=0
    log=output.with_suffix(".simulator.log").open("wb")
    process=subprocess.Popen(command,stdout=log,stderr=subprocess.STDOUT)
    start=time.monotonic();last_heartbeat=0;last_request=0;telemetry_setup_messages=0;types={}
    try:
        while time.monotonic()-start<45:
            now=time.monotonic()
            if heartbeats and now-last_heartbeat>=1:
                link.mav.heartbeat_send(mavutil.mavlink.MAV_TYPE_GCS,mavutil.mavlink.MAV_AUTOPILOT_INVALID,0,0,mavutil.mavlink.MAV_STATE_ACTIVE)
                last_heartbeat=now;telemetry_setup_messages+=1
            if heartbeats and now-last_request>=5:
                for mid in [mavutil.mavlink.MAVLINK_MSG_ID_GLOBAL_POSITION_INT,mavutil.mavlink.MAVLINK_MSG_ID_LOCAL_POSITION_NED]:
                    link.mav.command_long_send(link.target_system,link.target_component,mavutil.mavlink.MAV_CMD_SET_MESSAGE_INTERVAL,0,mid,250000,0,0,0,0,0)
                    telemetry_setup_messages+=1
                if family!="px4":
                    link.mav.request_data_stream_send(link.target_system,link.target_component,mavutil.mavlink.MAV_DATA_STREAM_ALL,4,1)
                    telemetry_setup_messages+=1
                last_request=now
            msg=link.recv_match(blocking=True,timeout=.5)
            if msg is None:
                if process.poll() is not None:break
                continue
            kind=msg.get_type();types[kind]=types.get(kind,0)+1
            if kind=="BAD_DATA":bad_data+=1;continue
            raw_data=msg.to_dict()
            unavailable={key:repr(value) for key,value in raw_data.items() if isinstance(value,float) and not math.isfinite(value)}
            data={key:(None if key in unavailable else value) for key,value in raw_data.items()}
            if kind=="HEARTBEAT":heartbeats.append(data)
            if kind in {"GLOBAL_POSITION_INT","LOCAL_POSITION_NED","ATTITUDE","VFR_HUD"}:
                records.append({"received_elapsed_s":round(time.monotonic()-start,4),"system":msg.get_srcSystem(),
                                "component":msg.get_srcComponent(),"payload":data,"unavailable_native_fields":unavailable,
                                "wire_mavlink_base64":base64.b64encode(bytes(msg.get_msgbuf())).decode()})
                required={"LOCAL_POSITION_NED":{"x","y","z"},"GLOBAL_POSITION_INT":{"lat","lon","alt"},"ATTITUDE":{"yaw"},"VFR_HUD":{"alt","heading"}}[kind]
                if required.intersection(unavailable):
                    records[-1]["forwarding_skipped"]="Required native field unavailable"
                elif kind!="GLOBAL_POSITION_INT" or abs(data["lat"])>10000000:
                    feed.send(family,data)
                else:
                    records[-1]["forwarding_skipped"]="Initial global position has no qualified latitude"
            valid=[r for r in records if r["payload"]["mavpackettype"]=="GLOBAL_POSITION_INT" and abs(r["payload"]["lat"])>10000000]
            if len(valid)>=8 and heartbeats:break
        assert heartbeats and any(h["type"]==expected_type for h in heartbeats),"Expected simulator heartbeat was not received"
        assert all(not h["base_mode"] & mavutil.mavlink.MAV_MODE_FLAG_SAFETY_ARMED for h in heartbeats),"Simulator must remain unarmed"
        positions=[r for r in records if r["payload"]["mavpackettype"]=="GLOBAL_POSITION_INT" and abs(r["payload"]["lat"])>10000000]
        assert len(positions)>=8,"No qualified simulator position stream"
        identity=json.loads(subprocess.check_output(["docker","image","inspect",image],text=True))[0]
        result={"schema":"tengwaross-native-mavlink-inspection-v1","simulation":True,"family":family,"image":image,
                "image_id":identity["Id"],"image_digests":identity.get("RepoDigests",[]),
                "elapsed_s":round(time.monotonic()-start,3),"messages":records,"heartbeats":heartbeats,
                "valid_global_positions":len(positions),"bad_data":bad_data,"outbound_telemetry_setup_messages":telemetry_setup_messages,"flight_control_commands":0,
                "workspace_deliveries":feed.receipts,
                "transport_normalization":"Nonfinite native values become JSON null; unavailable_native_fields names each field and wire_mavlink_base64 preserves the received packet.",
                "boundary":"Unarmed firmware SITL telemetry from loopback. Outbound messages negotiate telemetry only; flight-control commands are absent."}
        output.write_text(json.dumps(result,indent=2,allow_nan=False)+"\n")
        print(json.dumps({"status":"passed","family":family,"positions":len(positions),"messages":len(records),"out":str(output)}),flush=True)
    except Exception as exc:
        output.write_text(json.dumps({"status":"failed","error":str(exc),"family":family,"message_types":types,"messages":records,"heartbeats":heartbeats},indent=2)+"\n")
        raise
    finally:
        link.close()
        if process.poll() is None:
            subprocess.run(["docker","stop","--time","3",name],capture_output=True,timeout=10)
        try:process.wait(timeout=5)
        except subprocess.TimeoutExpired:process.terminate();process.wait(timeout=5)
        log.close()


if __name__=="__main__":
    main()
