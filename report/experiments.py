"""
experiments.py - the extra measurements of the final report (section 6).

    python report/experiments.py            all experiments (a few minutes)
    python report/experiments.py --quick    the same with fewer games and smaller mazes

The game itself never uses this file. It answers four questions:

    1. scaling      does the running time grow as the complexity analysis predicts?
    2. structures   what would the obvious alternative data structures have cost?
    3. heuristic    what does each part of the A* heuristic contribute?
    4. games        how fast is one AI decision, and how often does the runner win?

Timings are the best of several runs, in one process: close other programs first, and look at
the "timing check" lines. Everything except the timings is deterministic. The results are
printed and also written to report/results.json.
"""

from __future__ import annotations

import argparse
import gc
import json
import os
import platform
import random
import sys
import time
from collections import deque
from concurrent.futures import ProcessPoolExecutor
from functools import partial
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from mazechase.agents import runner as runner_module  # noqa: E402
from mazechase.agents.agent import Agent  # noqa: E402
from mazechase.agents.hunter import Hunter  # noqa: E402
from mazechase.agents.runner import Runner  # noqa: E402
from mazechase.algorithms import ALGORITHM_NAMES, ALGORITHMS, bfs, bfs_distances  # noqa: E402
from mazechase.benchmark import simulate  # noqa: E402
from mazechase.game import CLEARED  # noqa: E402
from mazechase.generator import generate_maze  # noqa: E402
from mazechase.maze import Cell, Maze, load_maps  # noqa: E402

NOWHERE: Cell = (0, 0)      # the corner of a maze is always a wall: a goal that is never found,
                            # so a search for it has to expand EVERY tile (the worst case)


def best_times(functions: dict, rounds: int) -> dict:
    """The fastest of `rounds` runs of every function, in milliseconds.

    The functions take turns (A B C, A B C, ...), so another program that disturbs the
    measurement hits all of them, not just one; the fastest run is the least disturbed one.
    The check compares the best odd with the best even round: a large difference means that
    the computer was too busy to measure.
    """
    runs: dict = {key: [] for key in functions}
    gc.collect()
    gc.disable()                                   # like Python's own timeit module
    try:
        for _ in range(rounds):
            for key, function in functions.items():
                function()                         # warm up: the first one to touch a maze would
                started = time.perf_counter()      # otherwise pay for loading it into the CPU cache
                function()
                runs[key].append((time.perf_counter() - started) * 1000.0)
    finally:
        gc.enable()
    spread = sorted(abs(min(times[::2]) / min(times[1::2]) - 1) for times in runs.values())
    print(f"   timing check, odd against even rounds: median difference {100 * spread[len(spread) // 2]:.1f} %, "
          f"largest {100 * spread[-1]:.1f} %")
    return {key: min(times) for key, times in runs.items()}


def big_maze(scale: int) -> Maze:
    """A generated maze `scale` times as wide and as high as the Labyrinth map, equally dense in loops."""
    return generate_maze(7, half_columns=6 * scale, lattice_rows=9 * scale, extra_loops=8 * scale * scale)


# ----------------------------------------------------------------------------------------
# 1) Scaling
# ----------------------------------------------------------------------------------------
def experiment_scaling(scales: list[int], pairs: int, rounds: int) -> list[dict]:
    print("\n1) SCALING - worst case: the goal does not exist, every tile is expanded (ms)")
    print(f"{'V':>7s} {'E':>7s} " + " ".join(f"{name:>9s}" for name in ALGORITHM_NAMES)
          + f"   | {pairs} random trips: tiles explored by BFS / A*, recursive DFS")
    mazes = [big_maze(scale) for scale in scales]
    searches = {(index, name): partial(ALGORITHMS[name], maze, maze.runner_start, NOWHERE)
                for index, maze in enumerate(mazes) for name in ALGORITHM_NAMES}
    for (index, _), search in searches.items():
        assert len(search().expanded) == mazes[index].vertex_count
    times = best_times(searches, rounds)
    rows = []
    for index, maze in enumerate(mazes):
        row: dict = {"V": maze.vertex_count, "E": maze.edge_count,
                     "worst_ms": {name: times[index, name] for name in ALGORITHM_NAMES}}
        rng = random.Random(1)
        trips = [tuple(rng.sample(maze.open_cells, 2)) for _ in range(pairs)]
        for name in ("BFS", "A*"):
            row[f"explored_{name}"] = sum(len(ALGORITHMS[name](maze, a, b).expanded) for a, b in trips) / pairs
        row["recursive_dfs"] = recursive_dfs_result(maze)
        rows.append(row)
        print(f"{row['V']:7d} {row['E']:7d} " + " ".join(f"{row['worst_ms'][name]:9.3f}" for name in ALGORITHM_NAMES)
              + f"   | {row['explored_BFS']:8.0f} / {row['explored_A*']:<8.0f} {row['recursive_dfs']}")
    return rows


def recursive_dfs_result(maze: Maze) -> str:
    """Would the textbook recursive DFS survive on this maze (Python's default recursion limit)?"""
    visited: set[Cell] = set()

    def visit(cell: Cell) -> None:
        visited.add(cell)
        for neighbor in maze.neighbors(cell):
            if neighbor not in visited:
                visit(neighbor)

    try:
        visit(maze.runner_start)
        return "ok"
    except RecursionError:
        return "RecursionError"


# ----------------------------------------------------------------------------------------
# 2) Data structures: the same algorithm, one structure replaced
# ----------------------------------------------------------------------------------------
def bfs_with_list_queue(maze: Maze, start: Cell) -> int:
    """BFS with a plain list as the queue: pop(0) has to move every other element, O(n)."""
    frontier, came_from = [start], {start: None}
    while frontier:
        current = frontier.pop(0)
        for neighbor in maze.neighbors(current):
            if neighbor not in came_from:
                came_from[neighbor] = current
                frontier.append(neighbor)
    return len(came_from)


def bfs_with_deque(maze: Maze, start: Cell) -> int:
    """The same loop with the deque the project uses."""
    frontier, came_from = deque([start]), {start: None}
    while frontier:
        current = frontier.popleft()
        for neighbor in maze.neighbors(current):
            if neighbor not in came_from:
                came_from[neighbor] = current
                frontier.append(neighbor)
    return len(came_from)


def adjacency_matrix(maze: Maze) -> list[bytearray]:
    """V x V bytes: matrix[a][b] == 1 if tiles number a and b are neighbours."""
    number = {cell: index for index, cell in enumerate(maze.open_cells)}
    matrix = [bytearray(maze.vertex_count) for _ in maze.open_cells]
    for cell, neighbors in maze.adjacency.items():
        for neighbor in neighbors:
            matrix[number[cell]][number[neighbor]] = 1
    return matrix


def bfs_with_matrix(matrix: list[bytearray], start: int) -> int:
    """BFS on an adjacency matrix. bytearray.find() scans a row at C speed - a fair chance for it."""
    frontier, came_from = deque([start]), {start: None}
    while frontier:
        current = frontier.popleft()
        row = matrix[current]
        neighbor = row.find(1)
        while neighbor != -1:
            if neighbor not in came_from:
                came_from[neighbor] = current
                frontier.append(neighbor)
            neighbor = row.find(1, neighbor + 1)
    return len(came_from)


def astar_with_list(maze: Maze, start: Cell, goal: Cell) -> int:
    """A* whose priority queue is an unsorted list: finding the minimum is O(n) for every pop."""
    manhattan = sys.modules["mazechase.algorithms.astar"].manhattan
    h_start = manhattan(maze, start, goal)
    frontier, g_cost, closed = [(h_start, h_start, start)], {start: 0}, set()
    while frontier:
        entry = min(frontier)
        frontier.remove(entry)
        current = entry[2]
        if current in closed:
            continue
        closed.add(current)
        if current == goal:
            break
        for neighbor in maze.neighbors(current):
            new_g = g_cost[current] + 1
            if neighbor not in g_cost or new_g < g_cost[neighbor]:
                g_cost[neighbor] = new_g
                h = manhattan(maze, neighbor, goal)
                frontier.append((new_g + h, h, neighbor))
    return len(closed)


def experiment_structures(scales: list[int], rounds: int) -> list[dict]:
    print("\n2) DATA STRUCTURES - full exploration of the maze (ms)")
    print(f"{'V':>7s} | {'deque':>9s} {'list.pop(0)':>11s} | {'adj. list':>9s} {'matrix':>9s} {'list KB':>8s} {'matrix KB':>9s}"
          f" | {'heap':>9s} {'list+min':>9s} {'peak':>6s}")
    mazes = [big_maze(scale) for scale in scales]
    matrices = [adjacency_matrix(maze) for maze in mazes]
    functions = {}
    for index, (maze, matrix) in enumerate(zip(mazes, matrices)):
        start, v = maze.runner_start, maze.vertex_count
        functions[index, "deque_ms"] = partial(bfs_with_deque, maze, start)
        functions[index, "list_queue_ms"] = partial(bfs_with_list_queue, maze, start)
        functions[index, "matrix_ms"] = partial(bfs_with_matrix, matrix, maze.open_cells.index(start))
        functions[index, "heap_ms"] = partial(ALGORITHMS["A*"], maze, start, NOWHERE)
        functions[index, "list_min_ms"] = partial(astar_with_list, maze, start, NOWHERE)
        for key in ("deque_ms", "list_queue_ms", "matrix_ms", "list_min_ms"):
            assert functions[index, key]() == v                # every variant visits every tile
    times = best_times(functions, rounds)
    rows = []
    for index, (maze, matrix) in enumerate(zip(mazes, matrices)):
        start, v = maze.runner_start, maze.vertex_count
        adjacency_bytes = sys.getsizeof(maze.adjacency) + sum(sys.getsizeof(n) for n in maze.adjacency.values())
        row = {
            "V": v,
            **{key: value for (number, key), value in times.items() if number == index},
            "bfs_peak": bfs(maze, start, NOWHERE).max_frontier,
            "astar_peak": ALGORITHMS["A*"](maze, start, NOWHERE).max_frontier,
            "adjacency_kb": adjacency_bytes / 1024,
            "matrix_kb": sum(sys.getsizeof(line) for line in matrix) / 1024,
        }
        rows.append(row)
        print(f"{v:7d} | {row['deque_ms']:9.3f} {row['list_queue_ms']:11.3f} | {row['deque_ms']:9.3f} {row['matrix_ms']:9.3f} "
              f"{row['adjacency_kb']:8.0f} {row['matrix_kb']:9.0f} | {row['heap_ms']:9.3f} {row['list_min_ms']:9.3f} {row['astar_peak']:6d}")
    return rows


# ----------------------------------------------------------------------------------------
# 3) The heuristic
# ----------------------------------------------------------------------------------------
def experiment_heuristic(pairs_per_map: int) -> dict:
    """The same trips as `main.py --compare`, solved by A* with three different heuristics."""
    print("\n3) HEURISTIC - A* on the same random trips as main.py --compare")
    module = sys.modules["mazechase.algorithms.astar"]
    original = module.manhattan
    variants = {
        "wrap-aware Manhattan (project)": original,
        "plain Manhattan (ignores tunnels)": lambda maze, a, b: abs(a[0] - b[0]) + abs(a[1] - b[1]),
        "h = 0 (Dijkstra)": lambda maze, a, b: 0,
    }
    rng = random.Random(1)
    trips = [(maze, *rng.sample(maze.open_cells, 2)) for maze in load_maps() for _ in range(pairs_per_map)]
    shortest = [bfs(maze, a, b).length for maze, a, b in trips]
    results = {}
    try:
        for label, heuristic in variants.items():
            module.manhattan = heuristic
            found = [ALGORITHMS["A*"](maze, a, b) for maze, a, b in trips]
            longer = [result.length - best for result, best in zip(found, shortest) if result.length > best]
            results[label] = {"explored": sum(len(r.expanded) for r in found) / len(trips),
                              "not_shortest": len(longer), "worst_extra_steps": max(longer, default=0), "trips": len(trips)}
            print(f"{label:36s} explored {results[label]['explored']:6.1f}   not shortest: {len(longer)}/{len(trips)}"
                  f"   worst detour: +{max(longer, default=0)}")
    finally:
        module.manhattan = original
    return results


# ----------------------------------------------------------------------------------------
# 4) Complete games
# ----------------------------------------------------------------------------------------
def experiment_decisions(seeds: int, replays: int = 5) -> dict:
    """Time every decision of complete games and count the graph searches each one needs.

    A game with the same seed repeats exactly, so every single decision can be measured once
    per replay. Its fastest time counts."""
    print(f"\n4a) ONE DECISION - {seeds} complete games per map, runner A*, 4 hunters, best of {replays} replays")
    samples: dict[str, list[tuple[float, int]]] = {}
    recorded = []
    passes = [0]

    def counted(function):
        def wrapper(*args, **kwargs):
            passes[0] += 1
            return function(*args, **kwargs)
        return wrapper

    def timed(kind, function):
        def wrapper(self, game):
            passes[0] = 0
            started = time.perf_counter()
            result = function(self, game)
            samples[kind].append(((time.perf_counter() - started) * 1000, passes[0]))
            return result
        return wrapper

    hunter_module = sys.modules["mazechase.agents.hunter"]
    saved = (Runner.choose_next_cell, Hunter.choose_next_cell, Agent.plan_route, runner_module.bfs_distances, hunter_module.bfs_distances)
    try:
        runner_module.bfs_distances = hunter_module.bfs_distances = counted(bfs_distances)
        Agent.plan_route = counted(Agent.plan_route)
        Runner.choose_next_cell = timed("runner", Runner.choose_next_cell)
        Hunter.choose_next_cell = timed("hunter", Hunter.choose_next_cell)
        for _ in range(replays):
            samples = {"runner": [], "hunter": []}
            recorded.append(samples)
            for maze in load_maps():
                for seed in range(1, seeds + 1):
                    simulate(maze, "A*", 4, seed)
    finally:
        (Runner.choose_next_cell, Hunter.choose_next_cell, Agent.plan_route,
         runner_module.bfs_distances, hunter_module.bfs_distances) = saved
    results = {}
    for kind in ("runner", "hunter"):
        assert len({tuple(n for _, n in replay[kind]) for replay in recorded}) == 1     # really the same games
        values = [min(decision) for decision in zip(*(replay[kind] for replay in recorded))]
        times = sorted(value for value, _ in values)
        results[kind] = {"decisions": len(times), "mean_ms": sum(times) / len(times),
                         "p99_ms": times[int(0.99 * len(times))], "max_ms": times[-1],
                         "mean_searches": sum(n for _, n in values) / len(values),
                         "max_searches": max(n for _, n in values)}
        print(f"{kind:7s} " + "  ".join(f"{key} {value:.3f}" if isinstance(value, float) else f"{key} {value}"
                                        for key, value in results[kind].items()))
    return results


def _ignore_danger(self: Runner, game, mode: str, goal: Cell) -> None:
    """The runner's planning step WITHOUT the rule 'tiles outside the territory are walls'."""
    avoid = set(game.power_orbs) if mode == "EAT" and goal not in game.power_orbs else set()
    result = self.plan_route(goal, frozenset(avoid - {self.cell, goal}))
    if not result.found:
        self.plan_route(goal)


def _play(job: tuple[int, str, int, bool]) -> dict:
    """One complete game in a worker process."""
    map_index, algorithm, seed, use_territory = job
    route_steps = [0]
    saved = Runner._plan_safe_route, Runner.plan_route

    def plan_route(self, goal, blocked=frozenset()):
        result = Agent.plan_route(self, goal, blocked)
        route_steps[0] += max(result.length, 0)
        return result

    try:
        Runner.plan_route = plan_route
        if not use_territory:
            Runner._plan_safe_route = _ignore_danger
        game = simulate(load_maps()[map_index], algorithm, 4, seed)
    finally:
        Runner._plan_safe_route = saved[0]
        del Runner.plan_route
    return {"cleared": game.status == CLEARED, "status": game.status, "deaths": game.deaths, "time": game.time,
            "searches": game.runner.searches, "explored": game.runner.nodes_expanded, "route_steps": route_steps[0]}


def experiment_games(games: int) -> list[dict]:
    print(f"\n4b) COMPLETE GAMES - {games} per map and runner algorithm (same seeds as main.py --benchmark --games {games})")
    maps = load_maps()
    settings = [(name, True) for name in ALGORITHM_NAMES] + [("A*", False)]
    jobs = [(m, name, seed, territory) for name, territory in settings for m in range(len(maps)) for seed in range(1, games + 1)]
    with ProcessPoolExecutor(max_workers=max(1, (os.cpu_count() or 2) // 2)) as pool:
        outcomes = iter(list(pool.map(_play, jobs, chunksize=4)))
    rows = []
    for name, territory in settings:
        for maze in maps:
            played = [next(outcomes) for _ in range(games)]
            searches = sum(game["searches"] for game in played)
            rows.append({"runner": name, "territory": territory, "map": maze.name, "games": games,
                         "cleared": sum(game["cleared"] for game in played),
                         "time_up": sum(game["status"] == "TIME UP" for game in played),
                         "deaths": sum(game["deaths"] for game in played) / games,
                         "time": sum(game["time"] for game in played) / games,
                         "explored": sum(game["explored"] for game in played) / searches,
                         "route": sum(game["route_steps"] for game in played) / searches})
        mine = rows[-len(maps):]
        total = len(maps) * games
        label = name + ("" if territory else " without the territory rule")
        print(f"{label:30s} cleared {sum(r['cleared'] for r in mine):4d}/{total}   "
              + "  ".join(f"{r['map']} {r['cleared']}" for r in mine)
              + f"   deaths {sum(r['deaths'] for r in mine) / len(maps):.2f}   time up {sum(r['time_up'] for r in mine)}"
              + f"   route {sum(r['route'] for r in mine) / len(maps):.1f} steps")
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description="The extra measurements of the final report.")
    parser.add_argument("--quick", action="store_true", help="fewer games and smaller mazes")
    quick = parser.parse_args().quick
    results = {
        "machine": f"{platform.system()} {platform.release()}, {platform.processor()}, Python {platform.python_version()}",
        "scaling": experiment_scaling([1, 2, 3, 4] if quick else [1, 2, 3, 4, 6, 8, 12, 16], 20 if quick else 100, rounds=20),
        "structures": experiment_structures([1, 2] if quick else [1, 2, 3, 4, 6, 8], rounds=20),
        "heuristic": experiment_heuristic(200),
        "decisions": experiment_decisions(1 if quick else 5),
        "games": experiment_games(5 if quick else 100),
    }
    target = Path(__file__).with_name("results.json")
    target.write_text(json.dumps(results, indent=1), encoding="utf-8")
    print(f"\nsaved {target}")


if __name__ == "__main__":
    main()
