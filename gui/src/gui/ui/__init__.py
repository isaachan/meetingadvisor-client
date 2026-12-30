def connection_action(*, capturing, auto_connect, stopped):
    if capturing:
        if auto_connect:
            return '' if stopped else '停止本次连接'
        return '断开'
    if auto_connect:
        return '重新连接' if stopped else ''
    return '连接'
