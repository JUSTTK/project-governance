"""确定性强连通分量分析。审计使用全部环内边，报告仅展示一条代表路径。"""
from collections import defaultdict, deque
from collections.abc import Iterator
from typing import Literal, TypedDict

Edge = tuple[str, str]
View = Literal["file", "module"]


class CycleGroup(TypedDict):
    view: View
    source: str
    edges: list[list[str]]
    cycle: list[str]


def _components(adj: dict[str, list[str]], reverse: dict[str, list[str]]) -> Iterator[list[str]]:
    """迭代 Kosaraju，长依赖链不消耗解释器递归栈。"""
    seen: set[str] = set()
    finished: list[str] = []
    for root in sorted(adj):
        if root in seen:
            continue
        seen.add(root)
        stack = [(root, iter(adj[root]))]
        while stack:
            node, children = stack[-1]
            child = next(children, None)
            if child is None:
                stack.pop()
                finished.append(node)
            elif child not in seen:
                seen.add(child)
                stack.append((child, iter(adj.get(child, []))))

    seen.clear()
    for root in reversed(finished):
        if root in seen:
            continue
        seen.add(root)
        component = []
        pending = [root]
        while pending:
            node = pending.pop()
            component.append(node)
            for child in reverse.get(node, ()):
                if child not in seen:
                    seen.add(child)
                    pending.append(child)
        if len(component) > 1:
            yield sorted(component)


def _witness(start: str, members: set[str], adj: dict[str, list[str]]) -> list[str]:
    """从最小节点寻找一条最短闭合路径，队列只存节点，避免复制整条路径。"""
    parent = {start: start}
    pending = deque([start])
    while pending:
        node = pending.popleft()
        for child in adj[node]:
            if child not in members:
                continue
            if child == start:
                path = [start, node]
                while path[-1] != start:
                    path.append(parent[path[-1]])
                return path[::-1]
            if child not in parent:
                parent[child] = node
                pending.append(child)
    raise AssertionError("nontrivial component must contain a cycle")


def cycle_groups(edges: set[Edge], view: View) -> list[CycleGroup]:
    """分量内每条边都参与至少一个环，无须枚举所有简单环。"""
    adj: dict[str, list[str]] = defaultdict(list)
    reverse: dict[str, list[str]] = defaultdict(list)
    for src, dst in sorted(edges):
        if src != dst:
            adj[src].append(dst)
            reverse[dst].append(src)
    groups: list[CycleGroup] = []
    for component in _components(adj, reverse):
        members = set(component)
        start = component[0]
        groups.append({
            "view": view,
            "source": start,
            "edges": [[u, v] for u in component for v in adj[u] if v in members],
            "cycle": _witness(start, members, adj),
        })
    return sorted(groups, key=lambda group: group["source"])
