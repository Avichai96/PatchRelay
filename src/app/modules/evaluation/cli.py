"""The command line of the evals: prepare, list, run and compare."""

import argparse
import asyncio
import logging
import sys
from pathlib import Path

import asyncpg

from app.client.postgres_client import PostgresConfig, postgres
from app.modules.evaluation.case import CaseCatalog, CaseError, EvalCase
from app.modules.evaluation.constants import (
    CASES_DIRECTORY,
    DATABASE,
    REPORTS_DIRECTORY,
)
from app.modules.evaluation.report import Comparison, EvalReport
from app.modules.evaluation.runner import EvalRunner
from app.modules.execution.agents.skills import SkillCatalog, SkillError


class EvalCli:
    """Parses arguments and runs one command; returns the exit code."""

    def main(self, argv: list[str]) -> int:
        args = self._parser().parse_args(argv)
        logging.basicConfig(level=logging.INFO, format="%(message)s")
        try:
            return {
                "prepare": self._prepare,
                "list": self._list,
                "run": self._run,
                "compare": self._compare,
            }[args.command](args)
        except (CaseError, SkillError, OSError) as error:
            EvalCli._say(f"error: {error}", error=True)
            return 2

    @staticmethod
    def _say(text: str, *, error: bool = False) -> None:
        (sys.stderr if error else sys.stdout).write(f"{text}\n")

    @staticmethod
    def _parser() -> argparse.ArgumentParser:
        parser = argparse.ArgumentParser(prog="local-eval")
        commands = parser.add_subparsers(dest="command", required=True)
        commands.add_parser("prepare", help="create the eval database if it is missing")
        commands.add_parser("list", help="list the cases")
        run = commands.add_parser("run", help="run the cases and write a report")
        run.add_argument("--label", required=True, help="the report's name")
        run.add_argument("--model", default="fake:fake", help="provider:model[@effort]")
        run.add_argument("--skills", type=Path, help="a directory of skill files")
        run.add_argument("--cases", default="", help="comma-separated case ids")
        run.add_argument("--repeat", type=int, default=1, help="tries per case")
        compare = commands.add_parser("compare", help="compare two reports")
        compare.add_argument("before", type=Path)
        compare.add_argument("after", type=Path)
        return parser

    @staticmethod
    def _prepare(_: argparse.Namespace) -> int:
        asyncio.run(EvalCli._create_database())
        return 0

    @staticmethod
    async def _create_database() -> None:
        config = PostgresConfig()
        password = config.password
        connection = await asyncpg.connect(
            host=config.host,
            port=config.port,
            user=config.user,
            password=password.get_secret_value() if password else None,
            database="postgres",
        )
        try:
            exists = await connection.fetchval(
                "SELECT 1 FROM pg_database WHERE datname = $1", DATABASE
            )
            if not exists:
                await connection.execute(f'CREATE DATABASE "{DATABASE}"')
        finally:
            await connection.close()

    @staticmethod
    def _list(_: argparse.Namespace) -> int:
        for case in CaseCatalog(CASES_DIRECTORY).load():
            EvalCli._say(f"{case.id:<28}{case.kind.value:<10}{case.title}")
        return 0

    @staticmethod
    def _run(args: argparse.Namespace) -> int:
        if PostgresConfig().database != DATABASE:
            EvalCli._say(f"error: refusing to run outside {DATABASE}", error=True)
            return 2
        ids = tuple(part for part in args.cases.split(",") if part)
        cases = CaseCatalog(CASES_DIRECTORY).load(ids)
        runner = EvalRunner(
            postgres, model=args.model, skills=SkillCatalog(args.skills)
        )
        report = asyncio.run(EvalCli._run_all(runner, cases, args.label, args.repeat))
        path = report.save(REPORTS_DIRECTORY)
        summary = report.summary()
        EvalCli._say(
            f"{summary.passed}/{summary.runs} passed, {summary.solved} solved,"
            f" {summary.tokens} tokens, cost {summary.cost}, {summary.seconds:.0f} s"
        )
        EvalCli._say(f"report: {path}")
        return 0

    @staticmethod
    async def _run_all(
        runner: EvalRunner, cases: list[EvalCase], label: str, repeat: int
    ) -> EvalReport:
        try:
            return await runner.run_all(cases, label=label, repeat=repeat)
        finally:
            await postgres.aclose()

    @staticmethod
    def _compare(args: argparse.Namespace) -> int:
        before, after = EvalReport.read(args.before), EvalReport.read(args.after)
        EvalCli._say(Comparison.text(before, after))
        return 0
