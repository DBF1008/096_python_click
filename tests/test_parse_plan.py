from __future__ import annotations

import pytest

import click
from click.core import ParameterSource


class TestSingleCommand:
    def test_mixed_sources(self, runner, monkeypatch):
        @click.command()
        @click.option("-v", "--verbose", is_flag=True)
        @click.option("--config", envvar="APP_CONFIG")
        @click.option("--retries", default=3)
        @click.argument("target")
        def cli(verbose, config, retries, target):
            pass

        monkeypatch.setenv("APP_CONFIG", "prod.yml")
        plan = cli.parse_plan(
            ["-v", "myhost"],
            auto_envvar_prefix="APP",
        )

        assert len(plan.entries) == 1
        entry = plan.entries[0]
        assert entry.command_path == "cli"
        assert entry.command is cli

        assert entry.params["verbose"].value is True
        assert entry.params["verbose"].source == ParameterSource.COMMANDLINE

        assert entry.params["config"].value == "prod.yml"
        assert entry.params["config"].source == ParameterSource.ENVIRONMENT

        assert entry.params["retries"].value == 3
        assert entry.params["retries"].source == ParameterSource.DEFAULT

        assert entry.params["target"].value == "myhost"
        assert entry.params["target"].source == ParameterSource.COMMANDLINE

    def test_param_types(self, runner):
        @click.command()
        @click.option("--name", default="world")
        @click.argument("count", type=int)
        def cli(name, count):
            pass

        plan = cli.parse_plan(["--name", "alice", "5"])

        assert plan.entries[0].params["name"].param_type == "option"
        assert plan.entries[0].params["name"].opts == ["--name"]
        assert plan.entries[0].params["count"].param_type == "argument"

    def test_default_map_source(self, runner):
        @click.command()
        @click.option("--name", default="default")
        def cli(name):
            pass

        plan = cli.parse_plan([], default_map={"name": "from_map"})

        p = plan.entries[0].params["name"]
        assert p.value == "from_map"
        assert p.source == ParameterSource.DEFAULT_MAP


class TestGroup:
    def test_group_with_subcommand(self, runner):
        @click.group()
        @click.option("-v", "--verbose", is_flag=True)
        def cli(verbose):
            pass

        @cli.command()
        @click.option("--target", required=True)
        @click.argument("name")
        def deploy(target, name):
            pass

        plan = cli.parse_plan(["-v", "deploy", "--target", "prod", "myapp"])

        assert len(plan.entries) == 2

        grp = plan.entries[0]
        assert grp.command_path == "cli"
        assert grp.params["verbose"].value is True
        assert grp.params["verbose"].source == ParameterSource.COMMANDLINE

        sub = plan.entries[1]
        assert sub.command_path == "cli deploy"
        assert sub.params["target"].value == "prod"
        assert sub.params["target"].source == ParameterSource.COMMANDLINE
        assert sub.params["name"].value == "myapp"

    def test_nested_groups(self, runner):
        @click.group()
        def cli():
            pass

        @cli.group()
        def db():
            pass

        @db.command()
        @click.option("--revision", default="head")
        def upgrade(revision):
            pass

        plan = cli.parse_plan(["db", "upgrade", "--revision", "abc123"])

        assert len(plan.entries) == 3
        assert plan.entries[0].command_path == "cli"
        assert plan.entries[1].command_path == "cli db"
        assert plan.entries[2].command_path == "cli db upgrade"
        assert plan.entries[2].params["revision"].value == "abc123"
        assert plan.entries[2].params["revision"].source == ParameterSource.COMMANDLINE

    def test_group_invoke_without_command(self, runner):
        @click.group(invoke_without_command=True)
        @click.option("--debug", is_flag=True)
        def cli(debug):
            pass

        @cli.command()
        def sub():
            pass

        plan = cli.parse_plan(["--debug"])

        assert len(plan.entries) == 1
        assert plan.entries[0].params["debug"].value is True


class TestChain:
    def test_chain_basic(self, runner):
        @click.group(chain=True)
        def cli():
            pass

        @cli.command()
        @click.option("--format", "fmt", default="tar")
        def sdist(fmt):
            pass

        @cli.command()
        @click.option("--format", "fmt", default="wheel")
        def bdist(fmt):
            pass

        plan = cli.parse_plan(["sdist", "--format", "zip", "bdist"])

        assert len(plan.entries) == 3

        assert plan.entries[0].command_path == "cli"
        assert plan.entries[1].command_path == "cli sdist"
        assert plan.entries[1].params["fmt"].value == "zip"
        assert plan.entries[1].params["fmt"].source == ParameterSource.COMMANDLINE

        assert plan.entries[2].command_path == "cli bdist"
        assert plan.entries[2].params["fmt"].value == "wheel"
        assert plan.entries[2].params["fmt"].source == ParameterSource.DEFAULT

    def test_chain_with_group_options(self, runner):
        @click.group(chain=True)
        @click.option("--debug", is_flag=True)
        def cli(debug):
            pass

        @cli.command()
        @click.argument("src")
        def copy(src):
            pass

        @cli.command()
        @click.option("--level", type=int, default=9)
        def compress(level):
            pass

        plan = cli.parse_plan(["--debug", "copy", "/tmp/a", "compress", "--level", "5"])

        assert len(plan.entries) == 3
        assert plan.entries[0].params["debug"].value is True
        assert plan.entries[1].params["src"].value == "/tmp/a"
        assert plan.entries[2].params["level"].value == 5
        assert plan.entries[2].params["level"].source == ParameterSource.COMMANDLINE

    def test_chain_repeated_command(self, runner):
        @click.group(chain=True)
        def cli():
            pass

        @cli.command()
        @click.argument("name")
        def step(name):
            pass

        plan = cli.parse_plan(["step", "a", "step", "b", "step", "c"])

        assert len(plan.entries) == 4
        assert plan.entries[1].params["name"].value == "a"
        assert plan.entries[2].params["name"].value == "b"
        assert plan.entries[3].params["name"].value == "c"


class TestFormat:
    def test_format_output(self, runner):
        @click.command()
        @click.option("-v", "--verbose", is_flag=True)
        @click.argument("target")
        def cli(verbose, target):
            pass

        plan = cli.parse_plan(["-v", "myhost"])
        output = plan.format()

        assert "Parse Plan" in output
        assert "Command: cli" in output
        assert "-v/--verbose" in output
        assert "True" in output
        assert "COMMANDLINE" in output
        assert "TARGET" in output
        assert "'myhost'" in output

    def test_format_nested(self, runner):
        @click.group()
        def cli():
            pass

        @cli.command()
        @click.option("--name", default="world")
        def greet(name):
            pass

        plan = cli.parse_plan(["greet", "--name", "alice"])
        output = plan.format()

        assert "Command: cli" in output
        assert "Subcommand: cli greet" in output
        assert "'alice'" in output


class TestToDict:
    def test_structure(self, runner):
        @click.command()
        @click.option("-n", "--name", default="world")
        @click.argument("count", type=int)
        def cli(name, count):
            pass

        plan = cli.parse_plan(["--name", "alice", "3"])
        d = plan.to_dict()

        assert isinstance(d, list)
        assert len(d) == 1
        entry = d[0]
        assert entry["command_path"] == "cli"
        assert "name" in entry["params"]
        assert entry["params"]["name"]["value"] == "alice"
        assert entry["params"]["name"]["source"] == "COMMANDLINE"
        assert entry["params"]["name"]["param_type"] == "option"
        assert entry["params"]["name"]["opts"] == ["-n", "--name"]
        assert entry["params"]["count"]["value"] == 3
        assert entry["params"]["count"]["param_type"] == "argument"

    def test_group_chain_structure(self, runner):
        @click.group(chain=True)
        def cli():
            pass

        @cli.command()
        @click.option("--flag", is_flag=True)
        def cmd1(flag):
            pass

        @cli.command()
        def cmd2():
            pass

        plan = cli.parse_plan(["cmd1", "--flag", "cmd2"])
        d = plan.to_dict()

        assert len(d) == 3
        assert d[0]["command_path"] == "cli"
        assert d[1]["command_path"] == "cli cmd1"
        assert d[1]["params"]["flag"]["value"] is True
        assert d[1]["params"]["flag"]["source"] == "COMMANDLINE"
        assert d[2]["command_path"] == "cli cmd2"


class TestRepr:
    def test_repr(self, runner):
        @click.group()
        def cli():
            pass

        @cli.command()
        def sub():
            pass

        plan = cli.parse_plan(["sub"])
        assert repr(plan) == "<ParsePlan ['cli', 'cli sub']>"


class TestEdgeCases:
    def test_no_params_command(self, runner):
        @click.command()
        def cli():
            pass

        plan = cli.parse_plan([])
        assert len(plan.entries) == 1
        assert plan.entries[0].params == {}

    def test_multiple_option(self, runner):
        @click.command()
        @click.option("-t", "--tag", multiple=True)
        def cli(tag):
            pass

        plan = cli.parse_plan(["-t", "v1", "-t", "v2"])
        assert plan.entries[0].params["tag"].value == ("v1", "v2")
        assert plan.entries[0].params["tag"].source == ParameterSource.COMMANDLINE

    def test_envvar_source(self, runner, monkeypatch):
        @click.command()
        @click.option("--db", envvar="DATABASE_URL")
        def cli(db):
            pass

        monkeypatch.setenv("DATABASE_URL", "postgres://localhost/test")
        plan = cli.parse_plan([])
        assert plan.entries[0].params["db"].value == "postgres://localhost/test"
        assert plan.entries[0].params["db"].source == ParameterSource.ENVIRONMENT

    def test_bool_flag_default(self, runner):
        @click.command()
        @click.option("--debug/--no-debug", default=False)
        def cli(debug):
            pass

        plan = cli.parse_plan(["--debug"])
        assert plan.entries[0].params["debug"].value is True
        assert plan.entries[0].params["debug"].source == ParameterSource.COMMANDLINE

        plan = cli.parse_plan([])
        assert plan.entries[0].params["debug"].value is False
        assert plan.entries[0].params["debug"].source == ParameterSource.DEFAULT

    def test_choice_type(self, runner):
        @click.command()
        @click.option("--color", type=click.Choice(["red", "green", "blue"]))
        def cli(color):
            pass

        plan = cli.parse_plan(["--color", "red"])
        assert plan.entries[0].params["color"].value == "red"

    def test_custom_prog_name(self, runner):
        @click.command()
        def cli():
            pass

        plan = cli.parse_plan([], prog_name="mytool")
        assert plan.entries[0].command_path == "mytool"
