"""Small reference model of DarwinBoot MemoryWindow.h. XNU adoption is a separate step."""

if __package__:
    from . import boot_view as bv
else:
    import boot_view as bv
m, w, check = bv.m, bv.w, bv.check


def eligible(rows, types):
    return m.merge([(a, b) for a, b, t, _, _ in rows if t in types])


def exclusions(rows, base, size, cap):
    """Exact bounded table. Prefer the newest pair on a tie, as the loader does."""
    check(type(cap) is int and 0 < cap <= 64, "E_TABLE_SLOTS")
    holes = m.subtract([(base, base + size)], eligible(rows, (1, 2, 7)))
    table = []
    for lo, hi in holes:
        if len(table) == cap:
            i = cap - 1
            least = lo - table[i][1]
            for k in range(cap - 1):
                gap = table[k + 1][0] - table[k][1]
                if gap < least:
                    i, least = k, gap
            if i == cap - 1:
                table[i] = (table[i][0], hi)
                continue
            table[i : i + 2] = [(table[i][0], table[i + 1][1])]
        table.append((lo, hi))
    return table


def outside(rows, base, size, cap):
    """No boot-services reclamation or input releases. Include both ends in the wire table."""
    check(type(cap) is int and 0 < cap <= 64, "E_TABLE_SLOTS")
    table = []
    segments = m.subtract(eligible(rows, (7,)), [(base, base + size)])
    for a, b in segments:
        if a > m.MAX - 65535:
            continue
        a, b = w.round_up(a, 65536), b // 65536 * 65536
        if b - a < w.M:
            continue
        if len(table) < cap:
            table.append((a, b))
        else:
            # Retain the slot order until the final sort. First minimum is replaced.
            k = min(range(cap), key=lambda j: table[j][1] - table[j][0])
            if b - a > table[k][1] - table[k][0]:
                table[k] = (a, b)
    return sorted(table)


def agreement(before, auto, after, head, bank, cap, display):
    """Strict supported case: apart from the loader head, no ownership drift between maps."""
    for rows in (before, auto, after):
        useful = eligible(rows, (1, 2, 7))
        check(
            not m.subtract(useful, bank[:2]) and not m.intersect(useful, [(cap, bank[1][1])]),
            "E_MAP_CEILING",
        )
        check(not m.subtract(display, eligible(rows, (0,))), "E_GOP_EFI")
        check(not m.subtract(eligible(rows, (7,)), bank[:2]), "E_MAP_BANK")
    # Preserve changes in descriptor grouping, not changes of owner or cache attributes.
    check(
        not m.subtract([head], eligible(before, (7,)))
        and not m.subtract([head], eligible(after, (1,))),
        "E_ALLOC_TYPE",
    )
    for typ in (7, 1, 2):
        attrs = {t[3] for rows in (before, auto, after) for t in rows if t[2] == typ}
        for attr in attrs:

            def rows_of(rows):
                return m.merge([(a, b) for a, b, t, u, _ in rows if t == typ and u == attr])

            pre, probe, post = (rows_of(row) for row in (before, auto, after))
            check(pre == probe, "E_PROBE_DRIFT")
            check(m.subtract(pre, [head]) == m.subtract(post, [head]), "E_MAP_DRIFT")
    # The same cache attributes must describe the head through the allocation.
    for attr in {u for rows in (before, after) for a, b, t, u, _ in rows if t in (1, 7)}:
        check(
            m.intersect([(a, b) for a, b, t, u, _ in before if t == 7 and u == attr], [head])
            == m.intersect([(a, b) for a, b, t, u, _ in after if t == 1 and u == attr], [head]),
            "E_HEAD_ATTRIBUTES",
        )
