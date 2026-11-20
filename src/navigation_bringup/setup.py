from glob import glob
from setuptools import setup
setup(name='navigation_bringup', version='0.1.0', packages=['navigation_bringup'],
      data_files=[
          ('share/ament_index/resource_index/packages', ['resource/navigation_bringup']),
          ('share/navigation_bringup', ['package.xml', 'LICENSE']),
          ('share/navigation_bringup/launch', glob('launch/*.launch.py')),
          ('share/navigation_bringup/behavior_trees', glob('behavior_trees/*.xml'))],
      install_requires=['setuptools', 'PyYAML'], zip_safe=True,
      maintainer='Tinker', maintainer_email='maintainer@example.com',
      description='Reusable Nav2 navigation orchestration for ROS 2 Humble.',
      license='Apache-2.0',
      entry_points={'console_scripts': [
          'wait_for_inputs = navigation_bringup.readiness:main',
          'wait_for_nav_ready = navigation_bringup.readiness:health_main',
          'render_config = navigation_bringup.config:main']})

