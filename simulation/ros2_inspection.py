"""Generate and receive synthetic inspection samples through native ROS 2 DDS.

Run in the official ros:jazzy-ros-base container with ROS_LOCALHOST_ONLY=1.
Two processes exchange geometry_msgs/PoseStamped and sensor_msgs/Image.
This script provides no commands, hardware devices or real observations.
"""
import argparse
import base64
import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",default="/evidence/ros2-received.json")
    parser.add_argument("--publisher",action="store_true")
    parser.add_argument("--workspace-url", help="Optional loopback URL for live inspection observations")
    parser.add_argument("--token-file", help="Private workspace token file")
    args=parser.parse_args()
    from feed_workspace import WorkspaceFeed
    feed=WorkspaceFeed(args.workspace_url,args.token_file)
    if os.environ.get("ROS_LOCALHOST_ONLY")!="1":
        raise SystemExit("Set ROS_LOCALHOST_ONLY=1 for this isolated synthetic test")
    import rclpy
    from rclpy.node import Node
    from geometry_msgs.msg import PoseStamped
    from sensor_msgs.msg import Image
    from rclpy.executors import ExternalShutdownException
    rclpy.init()
    node=Node("tengwaross_synthetic_publisher" if args.publisher else "tengwaross_inspection_subscriber")
    if args.publisher:
        pose_pub=node.create_publisher(PoseStamped,"/simulation/site/pose",10)
        image_pub=node.create_publisher(Image,"/simulation/site/image",10)
        deadline=time.monotonic()+12
        index=0
        try:
            while time.monotonic()<deadline:
                stamp=node.get_clock().now().to_msg()
                pose=PoseStamped();pose.header.frame_id="enu";pose.header.stamp=stamp
                pose.pose.position.x=-20.0+index*0.5;pose.pose.position.y=10.0;pose.pose.position.z=12.0
                pose.pose.orientation.w=1.0
                image=Image();image.header.frame_id="enu";image.header.stamp=stamp
                image.height=24;image.width=32;image.encoding="mono8";image.step=32;image.is_bigendian=0
                image.data=bytes((35+(x*3+y*2+index*7)%200 for y in range(24) for x in range(32)))
                pose_pub.publish(pose);image_pub.publish(image)
                rclpy.spin_once(node,timeout_sec=.02);time.sleep(.18);index+=1
        except (KeyboardInterrupt, ExternalShutdownException):
            pass
        finally:
            node.destroy_node()
            if rclpy.ok():rclpy.shutdown()
        return
    received={"pose":[],"image":[]}
    def header(msg):
        return {"frame_id":msg.header.frame_id,"stamp":{"sec":msg.header.stamp.sec,"nanosec":msg.header.stamp.nanosec}}
    def on_pose(msg):
        if len(received["pose"])<12:
            received["pose"].append({"op":"publish","topic":"/simulation/site/pose","msg":{
                "header":header(msg),"pose":{"position":{"x":msg.pose.position.x,"y":msg.pose.position.y,"z":msg.pose.position.z},
                    "orientation":{"x":0,"y":0,"z":0,"w":1}}}})
            feed.send("ros2",received["pose"][-1])
    def on_image(msg):
        if len(received["image"])<12:
            received["image"].append({"op":"publish","topic":"/simulation/site/image","msg":{
                "header":header(msg),"height":msg.height,"width":msg.width,"encoding":msg.encoding,
                "is_bigendian":msg.is_bigendian,"step":msg.step,"data":base64.b64encode(bytes(msg.data)).decode()}})
            feed.send("ros2",received["image"][-1])
    node.create_subscription(PoseStamped,"/simulation/site/pose",on_pose,10)
    node.create_subscription(Image,"/simulation/site/image",on_image,10)
    child=subprocess.Popen([sys.executable,__file__,"--publisher"],env=os.environ.copy())
    started=time.monotonic()
    try:
        while time.monotonic()-started<25 and min(map(len,received.values()))<12:
            rclpy.spin_once(node,timeout_sec=.2)
        assert min(map(len,received.values()))==12, "DDS receive timed out"
        assert received["pose"][0]["msg"]["pose"]["position"]!=received["pose"][-1]["msg"]["pose"]["position"]
        assert received["image"][0]["msg"]["data"]!=received["image"][-1]["msg"]["data"]
        result={"schema":"tengwaross-native-ros2-receipt-v1","simulation":True,
                "middleware":"rclpy through native DDS, separate publisher and subscriber processes",
                "ros_distro":os.environ.get("ROS_DISTRO"),"domain":os.environ.get("ROS_DOMAIN_ID"),
                "loopback_only":True,"command_output":False,"elapsed_s":round(time.monotonic()-started,3),
                "received":received,"workspace_deliveries":feed.receipts}
        result["image_sha256"]=[hashlib.sha256(base64.b64decode(x["msg"]["data"])).hexdigest() for x in received["image"]]
        path=Path(args.out);path.parent.mkdir(parents=True,exist_ok=True)
        path.write_text(json.dumps(result,indent=2)+"\n")
        print(json.dumps({"status":"passed","pose_messages":len(received["pose"]),"image_messages":len(received["image"]),"out":str(path)}),flush=True)
    finally:
        # The bounded publisher finishes naturally; avoid interrupting a DDS publish.
        try:child.wait(timeout=14)
        except subprocess.TimeoutExpired:
            child.terminate()
            try:child.wait(timeout=3)
            except subprocess.TimeoutExpired:child.kill();child.wait()
        node.destroy_node();rclpy.shutdown()


if __name__=="__main__":
    main()
