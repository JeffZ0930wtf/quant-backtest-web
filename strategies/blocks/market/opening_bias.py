"""仅从关闸转开闸的两日信号检查偏离，强信号可恢复正常规模。"""


def opening_size(params, *, current, average, strong, entry, was_open, previous_size):
    if entry and not was_open and not strong and average:
        if current >= average * (1 + float(params["bias_limit"]) / 100):
            return float(params["opening_size"]), False
    if strong and previous_size < 1:
        return 1.0, True
    return previous_size, False
