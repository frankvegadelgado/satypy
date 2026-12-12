import time

import networkx as nx

from .siriaisa.algorithm import FINAL_NAME, final_candidates, find_independent_dominating_set

from . import affine, reduction, utils


#: Assumption of the last stage: when the search for an independent dominating set without clause vertices (the
#: MIDS search of Siriaisa with the clause vertices forbidden) leaves vertices undominated, the formula is declared
#: unsatisfiable (such a set exists exactly when the formula is satisfiable, and the search is a heuristic). With False
#: the answer there is UNKNOWN, so that UNSATISFIABLE is printed only when it is proved. With True (the default) the
#: UNSATISFIABLE of that stage is an assumption, not a proof: the search may miss a set (the comment line
#: "c decided by" and the stage "mids (assumption)" say so).
ASSUME_SEARCH_COMPLETE = True

#: Branching on a clause falsified by the MIDS search (_branch). Off by default: solve does not branch, and when the
#: MIDS stages decide nothing the answer is the one of ASSUME_SEARCH_COMPLETE (UNSATISFIABLE by default, so that
#: without branching every answer is SATISFIABLE or UNSATISFIABLE). With True (or solve(..., branching=True),
#: or the option --branching of saty, batch_saty and test_saty) solve branches up to default_branch_depth(formula):
#: a formula is then answered UNSATISFIABLE by branching (stage "mids (branching)") when every branch is proved
#: unsatisfiable, and SATISFIABLE when a branch is satisfiable.
BRANCHING = False

#: Budgets of the Siriaisa 0.1.0 run on the graph with clause copies (reduction.reduce_cnf_to_mids_copies): its improvers
#: are turned off, so the base strategies c0 to c13 (with c0 given the literal vertices as its feedback vertex set and
#: its guided choices) do the work, in linear time, and c18 is the best of them, repaired. The guarantees used by
#: _solve hold for c18 because |c18| <= |c0|.
SIRIAISA_BUDGETS = dict(local_search_budget=0.0, search_rounds=0, search_budget=0.0, lns_budget=0.0,
                        consensus_rounds=0, refine_budget=0.0, ils_budget=0.0, work_floor=0, final_floor=0)


def siriaisa_on_copies(clauses):
    """Siriaisa 0.1.0 on the graph G_{phi,W} of the residual formula `clauses` (reduction.reduce_cnf_to_mids_copies),
    with the literal vertices as the feedback vertex set of c0 and N (the number of variables) as the lower bound.

    Returns (S, N, W, graph, info): the output c18 of Siriaisa, N, the number W of copies, the graph and the
    diagnostics of Siriaisa (info["c0_certified"] is True when c0 tried every independent subset of the literal
    vertices, that is when 2N <= 8)."""
    graph, num_variables, modulator, copies = reduction.reduce_cnf_to_mids_copies(clauses)
    info = {}
    found = final_candidates(graph, lower_bound=num_variables, modulator=modulator, info=info,
                             **SIRIAISA_BUDGETS)[FINAL_NAME]
    return found, num_variables, copies, graph, info


def default_branch_depth(formula):
    """Depth of the branching on a clause falsified by the MIDS search: max(2, floor(log_3(m + n))) for a formula with m
    clauses and n variables. Each level multiplies the work by the clause width, so for clauses of width 3 the branching solves
    (3^(d + 1) - 1) / 2 formulas, at most max(13, 3 * (m + n) / 2)."""
    size = len(formula) + len({abs(lit) for clause in formula for lit in clause})
    depth = 2
    while 3 ** (depth + 1) <= size:
        depth += 1
    return depth

CANDIDATES = ("the assignment", "the complement of the assignment", "the committed literals only")
COMPLETIONS = ("other variables True", "other variables False")


def check(sat_instance, base, answer, report=None):
    """Look for a satisfying assignment among a few candidates built from `answer`: the answer itself,
    its complement, and the committed literals alone, each completed with all remaining variables
    True or all False. If `report` is a dict it receives which candidate and completion succeeded and
    how many variables the completion had to fill."""
    variables = {abs(lit) for clause in sat_instance for lit in clause}
    for index, candidate in enumerate((base | answer, base | {-x for x in answer}, set(base))):
        if any(-lit in candidate for lit in candidate):
            continue
        assigned = {abs(lit) for lit in candidate}
        rest = [v for v in variables if v not in assigned]
        for which, completion in enumerate((set(rest), {-v for v in rest})):
            completed = candidate | completion
            if all(any(lit in completed for lit in clause)
                   for clause in sat_instance):
                if report is not None:
                    report.update(candidate=CANDIDATES[index], completion=COMPLETIONS[which] if rest else None,
                                  filled=len(rest))
                return True, frozenset(completed)
    return False, None


def _solve_two_sat(clauses):
    adjacency = {}
    reverse_adjacency = {}
    nodes = set()

    def add_edge(u, v):
        adjacency.setdefault(u, []).append(v)
        reverse_adjacency.setdefault(v, []).append(u)

    for clause in clauses:
        lits = list(clause)
        a = lits[0]
        b = lits[1] if len(lits) > 1 else lits[0]
        nodes.update((a, -a, b, -b))
        add_edge(-a, b)
        add_edge(-b, a)

    visited = set()
    finish_order = []
    for start in nodes:
        if start in visited:
            continue
        visited.add(start)
        stack = [(start, iter(adjacency.get(start, ())))]
        while stack:
            node, it = stack[-1]
            advanced = False
            for nxt in it:
                if nxt not in visited:
                    visited.add(nxt)
                    stack.append((nxt, iter(adjacency.get(nxt, ()))))
                    advanced = True
                    break
            if not advanced:
                finish_order.append(node)
                stack.pop()

    comp = {}
    comp_id = 0
    for start in reversed(finish_order):
        if start in comp:
            continue
        comp[start] = comp_id
        stack = [start]
        while stack:
            node = stack.pop()
            for nxt in reverse_adjacency.get(node, ()):
                if nxt not in comp:
                    comp[nxt] = comp_id
                    stack.append(nxt)
        comp_id += 1

    variables = {abs(lit) for lit in nodes}
    for v in variables:
        if comp[v] == comp[-v]:
            return False, None

    assignment = {v if comp[v] > comp[-v] else -v for v in variables}
    return True, assignment

def solve(formula, logger=None, stats=None, branch_depth=None, branching=None):
    """Decide a CNF formula; see _solve. This wrapper is the final certification gate: a
    SATISFIABLE answer is returned only if the assignment is consistent (no variable with both
    signs) and contains a literal of every clause of the original formula; otherwise the
    answer is downgraded to UNKNOWN.

    `branching` (default BRANCHING, which is False) turns the branching on; `branch_depth` is then its largest depth
    (default default_branch_depth(formula)). Without branching the depth is 0. The work of the top-level MIDS search
    is max(1 + 2d, R / 10) times the work of a search, d being branch_depth when it is positive and
    default_branch_depth(formula) otherwise, and R the number of searches of a branching to depth d at most, so the
    top-level search is the same with and without branching."""
    stats = {} if stats is None else stats
    stats["comments"] = []
    if branching is None:
        branching = BRANCHING
    if branch_depth is None:
        branch_depth = default_branch_depth(formula) if branching else 0
    stats["branch_depth"] = branch_depth
    depth = branch_depth if branch_depth > 0 else default_branch_depth(formula)
    width = max(3, max((len(clause) for clause in formula), default=3))
    runs = sum(width ** level for level in range(depth + 1))   # searches of a branching to depth `depth`, at most
    effort = max(1 + 2 * depth, -(-runs // 10))
    satisfiability, answer = _solve(formula, logger, stats, branch_depth, effort, top=True)
    if satisfiability is True:
        if answer is None:
            return None, None
        literals = set(answer)
        if any(-lit in literals for lit in literals) or not utils.satisfies(formula, literals):
            if logger is not None:
                utils.println("Certification failed: the assignment is rejected", logger)
            return None, None
    return satisfiability, answer


def _solve(formula, logger, stats, branch_depth, effort=1, top=False):
    """Decide a CNF formula given as a list of clauses (lists of non-zero integers; variable IDs
    need not be 1..n, contiguous or sorted).

    1. reduce_sat_to_simplified_sat: unit propagation and pure literals (UNSAT on conflicts);
    2. at the top level, if a clause is wider than 2: the XOR constraints written by the clauses are eliminated over
       GF(2) (affine.implied_clauses, work bounded by a constant); an inconsistent system proves the formula
       unsatisfiable, and the equations of at most three variables that follow from the system (variables fixed,
       equal or opposite, parities of three) are added as clauses, which the formula implies, and propagated;
    3. residual 2-SAT: solved exactly by _solve_two_sat;
    4. otherwise reduce_cnf_to_mids (the residual formula, directly: one vertex per literal, one vertex per clause;
       the two literals of a variable are joined by the independence edge and each clause is adjacent to its
       literals). The weighted local search of Siriaisa (find_independent_dominating_set with the clause vertices as
       its forbidden vertices) looks for an independent set without clause vertices that dominates every vertex: its
       vertices are then one literal per variable (the independence edge) and every clause vertex is dominated by a
       literal, so those literals satisfy the formula, and conversely every satisfying assignment gives such a set.
       The search runs with effort max(1 + 2d, R / 10) at the top level (d the branching depth, R the number of searches
       that the whole branching runs at most; the top-level search runs once) and 1 on every branch, so the extra
       work is at most a tenth of the work of the branching.
       - the search dominates every vertex: its literals are an assignment, which is verified (SATISFIABLE); if it
         does not satisfy the formula the next step runs;
       - otherwise siriaisa_on_copies runs Siriaisa 0.1.0 on the graph G_{phi,W} (W copies of every clause vertex,
         W the largest clause width; reduction.reduce_cnf_to_mids_copies) with the 2N literal vertices as the
         feedback vertex set of c0 and N as the lower bound. Every independent dominating set of G_{phi,W} with at
         most N vertices is a satisfying assignment, and every other one has more than N vertices. If Siriaisa's set
         has at most N vertices, its literals are verified (SATISFIABLE). If it has more and c0 tried every
         independent subset of the literal vertices (2N <= 8), the formula is unsatisfiable: for a satisfying
         assignment tau, the subset of the literals of tau gives c0 the set of these N literals, and the output is no
         larger than c0 (UNSATISFIABLE, proved);
       - otherwise, if branch_depth > 0, the formula is split on a shortest clause C falsified by the literals of the
         set completed with False (the formula implies C, so it is satisfiable iff some formula + [l], l in C, is) and
         each branch is decided by _solve with branch_depth - 1: SATISFIABLE if a branch is, UNSATISFIABLE if every
         branch is. Without branching (depth 0), or if a branch is UNKNOWN: UNSATISFIABLE if ASSUME_SEARCH_COMPLETE
         (the assumption that the search finds such a set whenever one exists), UNKNOWN otherwise.
       Comment lines in stats["comments"] report what the stage found.

    Returns (True, assignment) with a verified satisfying assignment (frozenset of literals),
    (False, None), or (None, None).
    If `stats` is a dict it receives the deciding stage and the sizes of the instances built.
    """
    stats = {} if stats is None else stats
    stats.setdefault("comments", [])

    def log(message):
        if logger is not None and "branch_depth" in stats:
            utils.println(message, logger)

    stats["stage"] = "empty"
    if not formula:
        return True, frozenset()
    if any(len(clause) == 0 for clause in formula):
        stats["stage"] = "empty clause"
        log("The formula contains the empty clause")
        stats["comments"].append("c decided by: the empty clause")
        return False, None
    variables = sorted({abs(lit) for clause in formula for lit in clause})
    max_variable = variables[-1]
    log(f"Formula: {len(variables)} variables, {len(formula)} clauses")

    xor = {}
    stats.update(variables=len(variables), clauses=len(formula), stage="simplification")
    clauses, solution = reduction.reduce_sat_to_simplified_sat(formula)
    if clauses is None:
        log("Simplification found a conflict")
        stats["comments"].append("c decided by: simplification (unit propagation found a conflict)")
        return False, None
    log(f"Simplification: {len(clauses)} clauses left, {len(solution)} literals committed")
    stats.update(residual_clauses=len(clauses), committed=len(solution))
    if not clauses:
        ok, assignment = check(formula, solution, set())
        if ok:
            stats["comments"].append("c decided by: simplification (unit propagation and pure literals)")
        return (True, assignment) if ok else (None, None)

    if top and any(len(clause) > 2 for clause in clauses):
        implied = affine.implied_clauses(clauses, xor)
        if implied is None:
            log("The XOR constraints of the formula are inconsistent")
            stats["stage"] = "xor"
            stats["comments"].append("c decided by: the XOR constraints of the formula (Gaussian elimination over "
                                     "GF(2) shows them inconsistent)")
            return False, None
        stats.update(xor_constraints=xor["xors"], xor_rank=xor["rank"], xor_implied=len(implied))
        if implied:
            log(f"XOR constraints: {xor['xors']} found (rank {xor['rank']}), {len(implied)} implied clauses added")
            again, committed = reduction.reduce_sat_to_simplified_sat(clauses + implied)
            if again is None:
                log("Simplification found a conflict")
                stats["stage"] = "xor"
                stats["comments"].append("c decided by: the XOR constraints of the formula (Gaussian elimination "
                                         "over GF(2) and unit propagation found a conflict)")
                return False, None
            clauses, solution = again, solution | committed
            log(f"Simplification: {len(clauses)} clauses left, {len(solution)} literals committed")
            stats.update(residual_clauses=len(clauses), committed=len(solution))
            if not clauses:
                ok, assignment = check(formula, solution, set())
                if ok:
                    stats["stage"] = "xor"
                    stats["comments"].append("c decided by: the XOR constraints of the formula (Gaussian "
                                             "elimination over GF(2) and unit propagation)")
                return (True, assignment) if ok else (None, None)

    if all(len(clause) <= 2 for clause in clauses):
        log("Residual formula is 2-SAT")
        stats["stage"] = "2-SAT"
        sat2, assignment = _solve_two_sat(clauses)
        if not sat2:
            stats["comments"].append("c decided by: 2-SAT (implication graph)")
            return False, None
        ok, checked = check(formula, solution, set(assignment))
        if ok:
            stats["comments"].append("c decided by: 2-SAT (implication graph)")
        return (True, checked) if ok else (None, None)

    graph, occurrences = reduction.reduce_cnf_to_mids(clauses)
    degree = max(d for _, d in graph.degree)
    log(f"MIDS instance: {graph.number_of_nodes()} vertices, {graph.number_of_edges()} edges, maximum degree {degree}, "
        f"{occurrences} variables")
    stats.update(mids_vertices=graph.number_of_nodes(), mids_edges=graph.number_of_edges(), mids_max_degree=degree,
                 mids_target=occurrences)
    started = time.time()
    clause_vertices = {vertex for vertex in graph if vertex[0] == "clause"}
    search = {}
    found = find_independent_dominating_set(graph, forbidden=clause_vertices, info=search, effort=effort)
    unsatisfied = search["undominated"]
    size = len(found)
    stats.update(mids_seconds=time.time() - started, mids_size=size, mids_unsatisfied=unsatisfied)
    log(f"MIDS search: {size} vertices selected, {unsatisfied} vertices undominated (N = {occurrences})")

    literals = reduction.decode_mids(found, max_variable)
    if unsatisfied == 0:
        ok, full = check(formula, solution, literals)
        if ok:
            log("MIDS: decoded assignment verified")
            stats["stage"] = "mids"
            stats["comments"].append(f"c decided by: MIDS graph (independent dominating set without clause vertices, N = {occurrences} variables)")
            return True, full
        log("MIDS: the decoded assignment does not satisfy the formula")

    started = time.time()
    chosen, num_variables, copies, copy_graph, siriaisa_info = siriaisa_on_copies(clauses)
    certified = bool(siriaisa_info.get("c0_certified"))
    stats.update(siriaisa_seconds=time.time() - started, siriaisa_vertices=copy_graph.number_of_nodes(),
                 siriaisa_edges=copy_graph.number_of_edges(), siriaisa_copies=copies, siriaisa_size=len(chosen),
                 siriaisa_certified=certified)
    log(f"Siriaisa on the graph with {copies} copies of every clause: {len(chosen)} vertices "
        f"(N = {num_variables}, c0 certified: {certified})")
    if len(chosen) <= num_variables:
        ok, full = check(formula, solution, reduction.decode_mids(chosen, max_variable))
        if ok:
            log("Siriaisa: decoded assignment verified")
            stats["stage"] = "mids (siriaisa)"
            stats["comments"].append(f"c decided by: Siriaisa on the graph with {copies} copies of every clause "
                                     f"(independent dominating set of N = {num_variables} vertices)")
            return True, full
    elif certified:
        log("Siriaisa: c0 tried every independent subset of the literal vertices and found no set of N vertices")
        stats["stage"] = "mids (c0 certificate)"
        stats["comments"].append(f"c decided by: Siriaisa's c0 on the graph with {copies} copies of every clause "
                                 f"(every independent subset of the {2 * num_variables} literal vertices tried, "
                                 f"{len(chosen)} > N = {num_variables} vertices)")
        return False, None

    if branch_depth > 0:
        decided = _branch(formula, clauses, solution, literals, unsatisfied, logger, stats, branch_depth)
        if decided is not None:
            return decided
    if ASSUME_SEARCH_COMPLETE:
        log("MIDS: the search left vertices undominated")
        stats["stage"] = "mids (assumption)"
        stats["comments"].append(f"c decided by: MIDS graph under the assumption that the search finds such a set "
                                 f"whenever one exists ({unsatisfied} vertices undominated, N = {occurrences})")
        return False, None
    stats["stage"] = "mids (undecided)"
    stats["comments"].append(f"c MIDS graph: the search left {unsatisfied} vertices undominated")
    return None, None


def _branch(formula, clauses, solution, literals, unsatisfied, logger, stats, branch_depth):
    """Exact split of the residual formula `clauses` on a clause falsified by `literals`.

    `literals` (the literals of the set found by the MIDS search, completed with False on the other variables) falsify some
    clauses. The formula implies each of its clauses C, so it is satisfiable iff clauses + [[l]] is for some literal l
    of C; every branch is decided by _solve with branch_depth - 1. Returns (True, assignment) if a branch is
    satisfiable and its assignment, with the committed literals `solution`, satisfies `formula`; (False, None) if every
    branch is unsatisfiable; None otherwise (the caller then keeps its own decision)."""
    variables = {abs(lit) for clause in clauses for lit in clause}
    completed = literals | {-v for v in variables if v not in literals and -v not in literals}
    falsified = [clause for clause in clauses if not any(lit in completed for lit in clause)]
    if not falsified:
        ok, full = check(formula, solution, completed)
        if ok:
            stats["stage"] = "mids (decoded)"
            stats["comments"].append("c decided by: MIDS graph (the literals of the MIDS search satisfy the "
                                     "formula)")
            return True, full
        return None
    clause = min(falsified, key=len)
    undecided = False
    for lit in sorted(clause, key=abs):
        branch_stats = {}
        satisfiability, answer = _solve(clauses + [[lit]], logger, branch_stats, branch_depth - 1)
        if satisfiability is True:
            ok, full = check(formula, solution, set(answer))
            if ok:
                stats["stage"] = "mids (branching)"
                stats["comments"].append(f"c decided by: branching on the clause {sorted(clause, key=abs)} falsified "
                                         f"by the MIDS search (branch {lit}: {branch_stats.get('stage', '')})")
                return True, full
            undecided = True
        elif satisfiability is None:
            undecided = True
    if undecided:
        return None
    stats["stage"] = "mids (branching)"
    stats["comments"].append(f"c decided by: branching on the clause {sorted(clause, key=abs)} falsified by the "
                             f"MIDS search (every branch unsatisfiable)")
    return False, None
