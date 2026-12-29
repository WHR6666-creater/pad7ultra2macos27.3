"""Compare declared kext dependencies to observed cross-image references.

The input is the original, pinned, unexecuted collection. Only aggregate
counts leave the verifier. A reference does not prove a runtime call.
"""
from __future__ import annotations

from collections import Counter, defaultdict

from .prelink import KERNEL
from .restore import require


def census(fixups, owner, executable):
    """Count references by pair of images. Reject a site spanning two images."""
    require(executable and KERNEL not in executable and None not in executable, "image set")
    known = set(executable) | {KERNEL}
    totals = Counter()
    for site, item in fixups.items():
        require(type(site) is int and 0 <= site <= (1 << 64)-8 and
                isinstance(item, (list, tuple)) and item and
                type(item[0]) is int and 0 <= item[0] < 1 << 64, "reference record")
        src = owner(site)
        dst = owner(item[0])
        require(src in known and dst in known and owner(site+7) == src, "unknown reference owner")
        totals[src, dst] += 1
    require(sum(totals.values()) == len(fixups) > 0, "reference inventory")
    return totals


def reach(pairs, initial):
    """Expand only along observed extension references. Each wave is simultaneous."""
    next_hop = defaultdict(set)
    for (a, b), n in pairs.items():
        require(type(n) is int and n > 0, "reference multiplicity")
        if a != b and KERNEL not in (a, b):
            next_hop[a].add(b)
    seen = set(initial)
    wave = set(initial)
    layers = []
    while wave:
        wave = {other for member in wave for other in next_hop[member]} - seen
        if wave:
            seen.update(wave)
            layers.append(len(wave))
    return seen, layers


def coverage(pairs, graph, group):
    require(group and group <= graph.keys() and KERNEL not in graph, "invalid selection")
    known = set(graph) | {KERNEL}
    require(all(src in known and dst in known for src, dst in pairs), "missing image metadata")
    require(all(graph[src] <= graph.keys() for src in graph), "dangling library")
    direct = {(src, dst) for src in group for dst in graph[src]}
    inter = {(src, dst) for src, dst in pairs if src in group and dst != KERNEL and dst != src}
    external = {key for key in inter if key[1] not in group}
    declared = {key for key in direct if key[1] not in group}
    reached, layers = reach(pairs, group)

    def sites(edges):
        return sum(pairs[key] for key in edges)

    return dict(
        self_sites=sum(n for (a, b), n in pairs.items() if a in group and a == b),
        kernel_sites=sum(n for (a, b), n in pairs.items() if a in group and b == KERNEL),
        cross_sites=sites(inter), cross_pairs=len(inter),
        outside_sites=sites(external), outside_pairs=len(external),
        outside_providers=len({b for _, b in external}),
        declared_outside_observed=len(declared & external),
        declared_outside_unobserved=len(declared - external),
        outside_without_direct_declaration=len(external - declared),
        pairs_without_direct_declaration=len(inter - direct),
        sites_without_direct_declaration=sites(inter - direct),
        additional_per_wave=layers, reachable=len(reached),
    )


def compare(pairs, graph, selected, declared):
    require(selected and selected <= declared <= graph.keys(), "inconsistent selections")
    reached, _ = reach(pairs, selected)
    groups = {"collection": set(graph), "declared": declared, "upstream_profile": selected}
    summaries = {label: coverage(pairs, graph, group) for label, group in groups.items()}
    return dict(
        recorded_sites=sum(pairs.values()),
        from_original_kernel=sum(n for (a, _), n in pairs.items() if a == KERNEL),
        groups=summaries,
        beyond_declared=len(reached - declared),
        declared_not_reached=len(declared - reached),
        same_members_as_declared=reached == declared,
    )
