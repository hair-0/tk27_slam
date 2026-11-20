"""Exercise failure boundaries in a separate ROS domain; no robot inputs."""
import os
from pathlib import Path
import signal
import subprocess
import tempfile

def main():
    assert os.environ.get('ROS_LOCALHOST_ONLY') == '1'
    assert int(os.environ.get('ROS_DOMAIN_ID', '0')) >= 100
    root=Path(__file__).resolve().parents[1]
    out=root/'log/failures'; out.mkdir(parents=True,exist_ok=True)
    cases=[
        ('missing_map', ['mode:=mapped'], 'mapped mode requires map', True),
        ('missing_stvl', ['mode:=mapless','dynamic_layer:=stvl'],
         "spatio_temporal_voxel_layer", True),
        ('invalid_mode', ['mode:=invalid'], 'invalid mode', True),
        ('input_timeout', ['mode:=mapless','odometry:=external','input_timeout:=1.0',
                           'use_sim_time:=true'], 'Input timeout', False),
    ]
    with tempfile.TemporaryDirectory() as directory:
        override=Path(directory)/'bad.yaml'
        override.write_text('controller_server:\n  ros__parameters:\n    FollowPath:\n      plugin: missing/Controller\n')
        cases.append(('activation_timeout', ['mode:=mapless','odometry:=external',
                       'wait_for_inputs:=false','nav_ready_timeout:=3.0',
                       'overrides:='+str(override)], 'activation failed or timed out', False))
        for name,args,expected,preflight in cases:
            log=out/(name+'.log')
            with log.open('w') as stream:
                process=subprocess.Popen(['ros2','launch','navigation_bringup','navigation.launch.py',
                    'namespace:=failure_test',*args],stdout=stream,stderr=subprocess.STDOUT,
                    start_new_session=True)
                try: status=process.wait(timeout=25)
                except subprocess.TimeoutExpired:
                    process.send_signal(signal.SIGINT)
                    try: process.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        os.killpg(process.pid,signal.SIGKILL);process.wait()
                    raise AssertionError(name+': failed to exit')
            text=log.read_text()
            assert status != 0,(name,status,text)
            assert expected in text,(name,text)
            if preflight: assert 'process started with pid' not in text,(name,text)
            if name == 'input_timeout': assert '[controller_server-' not in text
            print('PASS',name,'exit=',status,flush=True)
if __name__=='__main__': main()

