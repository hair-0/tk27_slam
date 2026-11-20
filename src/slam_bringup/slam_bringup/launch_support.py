"""Shared configuration loading and process supervision for SLAM launches."""

from pathlib import Path

import yaml


def read_yaml(filename):
    path = Path(filename).expanduser().resolve()
    if not path.is_file():
        raise RuntimeError(f'Configuration is not a file: {path}')
    try:
        data = yaml.safe_load(path.read_text(encoding='utf-8'))
    except (OSError, UnicodeError, yaml.YAMLError) as error:
        raise RuntimeError(f'Unable to read YAML configuration {path}: {error}') from error
    if not isinstance(data, dict):
        raise RuntimeError(f'Expected a YAML mapping: {path}')
    return str(path), data


def wildcard_parameters(path, data):
    wildcard = data.get('/**')
    if set(data) != {'/**'} or not isinstance(wildcard, dict):
        raise RuntimeError(f'Expected a single /** node selector in {path}')
    params = wildcard.get('ros__parameters')
    if set(wildcard) != {'ros__parameters'} or not isinstance(params, dict):
        raise RuntimeError(f'Expected only a ros__parameters mapping under /** in {path}')
    return params


def required_process_exit(event, context):
    if not context.is_shutdown:
        raise RuntimeError(f'SLAM process {event.process_name} exited unexpectedly '
                           f'(code {event.returncode})')
