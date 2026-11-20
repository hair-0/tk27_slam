import os

from setuptools import find_packages, setup

package_name = 'map_studio'


def tree(src, dest):
    """data_files entries installing every file under src into dest."""
    entries = []
    for root, _, files in os.walk(src):
        if files:
            rel = os.path.relpath(root, src)
            entries.append((os.path.normpath(os.path.join(dest, rel)),
                            [os.path.join(root, f) for f in files]))
    return entries


setup(
    name=package_name,
    version='0.1.0',
    packages=find_packages(exclude=['test']),
    data_files=[
        ('share/ament_index/resource_index/packages',
            ['resource/' + package_name]),
        ('share/' + package_name, ['package.xml', 'requirements.txt', 'README.md']),
        ('share/' + package_name + '/launch', ['launch/sim_base.launch.py', 'launch/map_saver.launch.py']),
    ] + tree('web/dist', 'share/' + package_name + '/web'),
    scripts=['scripts/server'],
    install_requires=['setuptools'],
    zip_safe=True,
    maintainer='Cindy',
    maintainer_email='cindy.w0135@gmail.com',
    description='Map Studio: web GUI to build maps (SLAM + teleop), view them, localize and mark named poses.',
    license='Apache License 2.0',
    tests_require=['pytest'],
)
