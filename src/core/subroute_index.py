def subroute_of(subroutes, index: int) -> tuple[int, int]:
    """将全局点位索引转换为子路线索引和路线内索引。"""
    if index < 0:
        raise IndexError(index)
    offset = 0
    for sub_index, sub in enumerate(subroutes):
        if index < offset + len(sub.points):
            return sub_index, index - offset
        offset += len(sub.points)
    raise IndexError(index)


def subroute_offset(subroutes, subroute: int) -> int:
    """返回指定子路线首个点位的全局偏移量。"""
    if not 0 <= subroute < len(subroutes):
        raise IndexError(subroute)
    return sum(len(sub.points) for sub in subroutes[:subroute])
