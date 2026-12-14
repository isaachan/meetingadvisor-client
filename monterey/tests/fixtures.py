def inventory():
    return {'devices': [
        {'id': 1, 'uid': 'blackhole', 'name': 'BlackHole 2ch', 'inputs': 2,
         'outputs': 2, 'alive': True, 'subdevices': []},
        {'id': 2, 'uid': 'speakers', 'name': 'Speakers', 'inputs': 0,
         'outputs': 2, 'alive': True, 'subdevices': []},
        {'id': 3, 'uid': 'mic', 'name': 'Microphone', 'inputs': 1,
         'outputs': 0, 'alive': True, 'subdevices': []},
        {'id': 4, 'uid': 'multi', 'name': 'Meeting Output', 'inputs': 0,
         'outputs': 2, 'alive': True, 'subdevices': ['speakers', 'blackhole']},
    ], 'default_input': 'mic', 'default_output': 'speakers', 'system_output': 'speakers',
        'permissions': {'screen': True, 'accessibility': True, 'microphone': 'granted'}}


def settings():
    return {'monterey_virtual_uid': 'blackhole', 'monterey_output_uid': 'multi',
            'monterey_route_confirmed': 'true'}
