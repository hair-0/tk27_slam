"""Start the MID360 driver using the shared robot profile."""

from navigation_bringup.profile_launch import profile_description


def generate_launch_description():
    return profile_description('mid360')
