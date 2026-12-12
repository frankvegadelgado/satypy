#                          SAT Solver
#                           SATYPY
#                          Frank Vega
#                      April 29th, 2026

import argparse
import os
import time

from . import parser
from . import applogger
from . import utils
from . import algorithm


BRUTE_FORCE_MAX_VARIABLES = 30


def sat_solver(inputFile, verbose=False, timed=False, log=False, bruteForce=False, approximation=False, count=False,
               branching=False):
    """Solves a CNF formula.

    Args:
        inputFile: Input file path.
        verbose: Enable verbose output.
        timed: Enable timer output.
        log: Enable file logging.
        bruteForce: Also solve by exhaustive search (formulas with at most 30 variables).
        approximation: Also solve with a known SAT solver (MiniSat 2.2 via python-sat).
        count: Only state SATISFIABLE / UNSATISFIABLE / UNKNOWN instead of the assignment.
        branching: Branch on a clause falsified by the MIDS search (off by default).
    """

    logger = applogger.Logger(applogger.FileLogger() if (log) else applogger.ConsoleLogger(verbose))
    started = 0.0
    filename = os.path.basename(inputFile)
    comparing = bruteForce or approximation

    # Read and parse a dimacs file
    utils.println("Pre-processing started", logger)
    if timed:
        started = time.time()

    formula = parser.read(inputFile)

    if timed:
        utils.println(f"Pre-processing done in: {(time.time() - started) * 1000.0} milliseconds", logger)
    else:
        utils.println("Pre-processing done", logger)

    reference = None
    if approximation:
        utils.println("MiniSat started", logger)
        started = time.time()
        reference = utils.minisat_solve(formula)
        utils.println(f"MiniSat done in: {(time.time() - started) * 1000.0} milliseconds", logger)
        utils.output(f"{filename}: (MiniSat) {utils.string_result_format(*reference, count)}", logger, log)

    if bruteForce:
        variables = len({abs(lit) for clause in formula for lit in clause})
        if variables > BRUTE_FORCE_MAX_VARIABLES:
            utils.output(f"{filename}: (Brute Force) skipped, {variables} variables exceed {BRUTE_FORCE_MAX_VARIABLES}",
                         logger, log)
        else:
            utils.println("A solution with an exponential-time complexity started", logger)
            started = time.time()
            brute = utils.brute_force_solve(formula)
            utils.println(f"A solution with an exponential-time complexity done in: {(time.time() - started) * 1000.0} milliseconds", logger)
            utils.output(f"{filename}: (Brute Force) {utils.string_result_format(*brute, count)}", logger, log)
            reference = reference or brute

    # Solving the Boolean Formula
    utils.println("Solving the problem started", logger)
    if timed:
        started = time.time()

    stats = {}
    satisfiability, answer = algorithm.solve(formula, logger, stats=stats, branching=branching)

    if timed:
        utils.println(f"Solving the problem done in: {(time.time() - started) * 1000.0} milliseconds", logger)
    else:
        utils.println("Solving the problem done", logger)

    # Output the solution, preceded by DIMACS comment lines on what the deciding stage found
    for comment in stats.get("comments", []):
        utils.output(f"{filename}: {comment}" if comparing else comment, logger, verbose or log)
    result = utils.string_result_format(satisfiability, answer, count)
    line = f"{filename}: (SatyPy) {result}" if comparing else result
    if log or verbose:
        utils.println(line, logger)
    if log or not verbose:
        print(line)

    if satisfiability is True and answer is not None and not utils.satisfies(formula, answer):
        utils.output("c ERROR: the SatyPy assignment does not satisfy the formula", logger, verbose or log)
    if reference is not None and satisfiability is not None and satisfiability != reference[0]:
        utils.output("c ERROR: SatyPy disagrees with the reference solver", logger, verbose or log)

    # Compare against benchmark expectation encoded in the file name (yes/no).
    expected = getattr(formula, "expected_satisfiable", None)
    if expected is not None and satisfiability is not None and satisfiability != expected:
        utils.output(
            f"c WARNING: result disagrees with benchmark expectation "
            f"({'SATISFIABLE' if expected else 'UNSATISFIABLE'})",
            logger, verbose or log)


def main():

    # Define the parameters
    helper = argparse.ArgumentParser(prog="saty", description='Solve the Boolean Satisfiability (SAT) problem using a DIMACS file as input.')
    helper.add_argument('-i', '--inputFile', type=str, help='Input file path', required=True)
    helper.add_argument('-a', '--approximation', action='store_true', help='enable comparison with a known SAT solver (MiniSat 2.2 via python-sat)')
    helper.add_argument('-b', '--bruteForce', action='store_true', help='enable comparison with the exponential-time brute-force approach (at most 30 variables)')
    helper.add_argument('-c', '--count', action='store_true', help='only state whether the formula is SATISFIABLE, UNSATISFIABLE or UNKNOWN')
    helper.add_argument('-v', '--verbose', action='store_true', help='Enable verbose output')
    helper.add_argument('-t', '--timer', action='store_true', help='Enable timer output')
    helper.add_argument('-l', '--log', action='store_true', help='Enable file logging')
    helper.add_argument('--branching', action='store_true', help='branch on a clause falsified by the MIDS search '
                        '(off by default; with it an UNSATISFIABLE answer can be proved by branching)')
    helper.add_argument('--version', action='version', version='%(prog)s 0.0.7')

    # Initialize the parameters
    args = helper.parse_args()
    sat_solver(args.inputFile,
               verbose=args.verbose,
               timed=args.timer,
               log=args.log,
               bruteForce=args.bruteForce,
               approximation=args.approximation,
               count=args.count,
               branching=args.branching)


if __name__ == "__main__":
    main()
