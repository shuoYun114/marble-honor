"""Locked r63 panel release artifacts."""
PINS = {
    'system/framework/marblehook/marblehook-core.dex': '9f53538385ed514170b83d6691412a1f9886eaa590ec8e351bcb11d5c2655d22',
    'system/priv-app/MarbleHookSettings/MarbleHookSettings.apk': '69f49fa41b0176b746f13f76055a88e4206156c074f1a929a249372f51fdb26b',
    'system/framework/marblehook/lockpanel.apk': 'e6d3d4d6bd3e8f250dd8132bc224c02756d9c7b7dbc8d0d7a2c1f23a772c8906',
    'system/etc/marblehook/modules.d/lockpanel.json': 'e07e3b00f51086b880db54cdcc8cef7d047019fb90894f1c961d763473f61a0a',
}

MODULE_PINS = {
    **PINS,
    'system/framework/marblehook/gallery-compat.apk': '75c58a331ea454be3cd2369cf1aa6b9a76ea8ec9a0014c7377879b30e82da893',
    'system/etc/marblehook/modules.d/gallery-compat.json': '3ca8a9658549fa64b350ce1f2a5ed6381d4cd1537342e6af6cbe5baf187939a1',
    'system/framework/marblehook/marblehook-core.dex': '965ba1e95db206ec9ddf3bec51afac1f5972a6c54ff0c45d1693e2b4d351d5f6',
    'system/priv-app/MarbleHookSettings/MarbleHookSettings.apk': '8fa0291d0e2426d814d1044fcf1d6b79563cd20e63f54aad5d9c395275af3a9b',
}

PANEL_ONLY = ('system/framework/marblehook/lockpanel.apk', 'system/etc/marblehook/modules.d/lockpanel.json')
CLEAN_MODULE_PINS = {k: v for k, v in MODULE_PINS.items() if k not in PANEL_ONLY}
CLEAN_MODULE_PINS['system/priv-app/MarbleHookSettings/MarbleHookSettings.apk'] = '629e06b262935193558dff798acf80972442dfea34ae57c10b5059e0920af29f'


def check_no_panel(image):
    for path in PANEL_ONLY:
        directory, name = path.rsplit('/', 1)
        if name in image.children(directory):
            raise ValueError('Unexpected bundled panel: ' + path)
