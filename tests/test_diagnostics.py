"""Tests for the command diagnostic API (Group.diagnose_commands) and
its integration with shell completion.
"""

import click
from click.core import CommandConflict
from click.core import CommandEntry
from click.core import GroupDiagnostic


# ---------------------------------------------------------------------------
# Basic Group diagnostics
# ---------------------------------------------------------------------------


class TestGroupDiagnostics:
    def test_basic_group_no_conflicts(self):
        """A plain group with distinct names has no conflicts."""
        cli = click.Group("cli")

        @cli.command()
        def foo():
            pass

        @cli.command()
        def bar():
            pass

        @cli.command()
        def baz():
            pass

        ctx = click.Context(cli)
        diag = cli.diagnose_commands(ctx)

        assert isinstance(diag, GroupDiagnostic)
        assert diag.group_name == "cli"
        assert len(diag.entries) == 3
        assert diag.conflicts == {}

        names = {e.name for e in diag.entries}
        assert names == {"foo", "bar", "baz"}

        # All entries have source=None for a plain group.
        for entry in diag.entries:
            assert entry.source is None

    def test_empty_group(self):
        """An empty group produces an empty diagnostic."""
        cli = click.Group("empty")
        ctx = click.Context(cli)
        diag = cli.diagnose_commands(ctx)

        assert diag.entries == []
        assert diag.conflicts == {}
        assert diag.resolution_order == []

    def test_resolution_order_alphabetical(self):
        """Without normalization, resolution order is alphabetical."""
        cli = click.Group("cli")

        @cli.command()
        def charlie():
            pass

        @cli.command()
        def alpha():
            pass

        @cli.command()
        def bravo():
            pass

        ctx = click.Context(cli)
        diag = cli.diagnose_commands(ctx)

        assert diag.resolution_order == ["alpha", "bravo", "charlie"]

    def test_hidden_commands_included(self):
        """Hidden commands appear in the diagnostic entries."""
        cli = click.Group("cli")

        @cli.command()
        def visible():
            pass

        @cli.command(hidden=True)
        def secret():
            pass

        ctx = click.Context(cli)
        diag = cli.diagnose_commands(ctx)

        names = {e.name for e in diag.entries}
        assert names == {"visible", "secret"}

        secret_entry = next(e for e in diag.entries if e.name == "secret")
        assert secret_entry.hidden is True

        visible_entry = next(e for e in diag.entries if e.name == "visible")
        assert visible_entry.hidden is False

    def test_entry_command_reference(self):
        """Each entry holds a reference to the actual Command object."""
        cli = click.Group("cli")

        @cli.command()
        def deploy():
            """Deploy the application."""
            pass

        ctx = click.Context(cli)
        diag = cli.diagnose_commands(ctx)

        entry = diag.entries[0]
        assert entry.name == "deploy"
        assert entry.command is deploy
        assert entry.command.help == "Deploy the application."


# ---------------------------------------------------------------------------
# Normalization conflicts
# ---------------------------------------------------------------------------


class TestNormalizationConflicts:
    def test_normalization_conflict(self):
        """Case-insensitive normalization causes 'Foo' and 'foo' to
        collide."""
        ctx_settings = dict(token_normalize_func=lambda x: x.lower())
        cli = click.Group("cli", context_settings=ctx_settings)

        @cli.command(name="Foo")
        def foo_upper():
            pass

        @cli.command(name="foo")
        def foo_lower():
            pass

        ctx = click.Context(cli)
        ctx.token_normalize_func = ctx_settings["token_normalize_func"]
        diag = cli.diagnose_commands(ctx)

        assert len(diag.conflicts) == 1
        assert "foo" in diag.conflicts

        conflict = diag.conflicts["foo"]
        assert isinstance(conflict, CommandConflict)
        assert conflict.normalized == "foo"
        assert len(conflict.entries) == 2
        assert conflict.winner.name == "Foo"  # First alphabetically

        entry_names = {e.name for e in conflict.entries}
        assert entry_names == {"Foo", "foo"}

    def test_no_normalization_no_conflict(self):
        """Without token_normalize_func, 'Foo' and 'foo' are distinct."""
        cli = click.Group("cli")

        @cli.command(name="Foo")
        def foo_upper():
            pass

        @cli.command(name="foo")
        def foo_lower():
            pass

        ctx = click.Context(cli)
        diag = cli.diagnose_commands(ctx)

        assert diag.conflicts == {}
        assert len(diag.entries) == 2

    def test_custom_normalization(self):
        """A custom normalization (strip dashes) creates a conflict."""
        cli = click.Group(
            "cli",
            context_settings=dict(
                token_normalize_func=lambda x: x.replace("-", "").lower()
            ),
        )

        @cli.command(name="my-cmd")
        def my_cmd():
            pass

        @cli.command(name="mycmd")
        def mycmd():
            pass

        ctx = click.Context(cli)
        ctx.token_normalize_func = lambda x: x.replace("-", "").lower()
        diag = cli.diagnose_commands(ctx)

        assert len(diag.conflicts) == 1
        assert "mycmd" in diag.conflicts
        conflict = diag.conflicts["mycmd"]
        assert len(conflict.entries) == 2

    def test_three_way_normalization_conflict(self):
        """Three commands that all normalize to the same key."""
        cli = click.Group(
            "cli",
            context_settings=dict(token_normalize_func=lambda x: x.lower()),
        )

        @cli.command(name="Status")
        def status_title():
            pass

        @cli.command(name="STATUS")
        def status_upper():
            pass

        @cli.command(name="status")
        def status_lower():
            pass

        ctx = click.Context(cli)
        ctx.token_normalize_func = lambda x: x.lower()
        diag = cli.diagnose_commands(ctx)

        assert len(diag.conflicts) == 1
        conflict = diag.conflicts["status"]
        assert len(conflict.entries) == 3

        names = {e.name for e in conflict.entries}
        assert names == {"Status", "STATUS", "status"}

    def test_resolution_order_with_normalization_conflict(self):
        """The winner appears first in resolution_order for its
        normalized key."""
        cli = click.Group(
            "cli",
            context_settings=dict(token_normalize_func=lambda x: x.lower()),
        )

        @cli.command(name="Zoo")
        def zoo():
            pass

        @cli.command(name="Alpha")
        def alpha():
            pass

        @cli.command(name="alpha")
        def alpha_lower():
            pass

        ctx = click.Context(cli)
        ctx.token_normalize_func = lambda x: x.lower()
        diag = cli.diagnose_commands(ctx)

        # "Alpha" wins over "alpha" (first alphabetically in list_commands).
        assert diag.resolution_order.index("Alpha") < diag.resolution_order.index(
            "alpha"
        )
        # "Zoo" has no conflict, placed between normalized keys.
        assert "Zoo" in diag.resolution_order


# ---------------------------------------------------------------------------
# CommandCollection diagnostics
# ---------------------------------------------------------------------------


class TestCommandCollectionDiagnostics:
    def test_source_tracking(self):
        """Each entry has the correct source label."""
        net_group = click.Group("network")

        @net_group.command()
        def ping():
            pass

        @net_group.command()
        def traceroute():
            pass

        cli = click.CommandCollection("cli", sources=[net_group])

        @cli.command()
        def help_cmd():
            pass

        ctx = click.Context(cli)
        diag = cli.diagnose_commands(ctx)

        own_entries = [e for e in diag.entries if e.source is None]
        source_entries = [e for e in diag.entries if e.source is not None]

        assert len(own_entries) == 1
        # Click auto-strips the -cmd suffix: help_cmd → "help".
        assert own_entries[0].name == "help"

        assert len(source_entries) == 2
        source_names = {e.name for e in source_entries}
        assert source_names == {"ping", "traceroute"}

        # Source label should be the repr of the source group.
        for entry in source_entries:
            assert entry.source == repr(net_group)

    def test_source_conflict(self):
        """Same command name in two sources creates a conflict."""
        group_a = click.Group("group-a")

        @group_a.command()
        def build():
            """Build from group A."""
            pass

        @group_a.command()
        def test():
            """Test from group A."""
            pass

        group_b = click.Group("group-b")

        @group_b.command()
        def build_b():
            """Build from group B."""
            pass

        group_b.commands["build"] = build_b  # Same name as group_a

        @group_b.command()
        def deploy():
            """Deploy from group B."""
            pass

        cli = click.CommandCollection("cli", sources=[group_a, group_b])
        ctx = click.Context(cli)
        diag = cli.diagnose_commands(ctx)

        # "build" appears in both sources → conflict.
        assert "build" in diag.conflicts
        conflict = diag.conflicts["build"]
        assert len(conflict.entries) == 2

        # First source wins.
        assert conflict.winner.source == repr(group_a)

    def test_own_commands_win_over_sources(self):
        """A command registered directly on the CommandCollection
        shadows the same name in a source."""
        source = click.Group("source")

        @source.command()
        def run():
            """Source run."""
            pass

        cli = click.CommandCollection("cli", sources=[source])

        @cli.command()
        def run_own():
            """Own run."""
            pass

        cli.commands["run"] = run_own  # Override source's "run"

        ctx = click.Context(cli)
        diag = cli.diagnose_commands(ctx)

        # "run" is a conflict: own + source.
        assert "run" in diag.conflicts
        conflict = diag.conflicts["run"]
        assert conflict.winner.source is None  # Own command wins.
        assert conflict.winner.command is run_own

    def test_source_priority_order(self):
        """First source has higher priority than second source."""
        group_a = click.Group("a")

        @group_a.command()
        def shared():
            pass

        group_b = click.Group("b")

        @group_b.command()
        def shared_b():
            pass

        group_b.commands["shared"] = shared_b

        cli = click.CommandCollection("cli", sources=[group_a, group_b])
        ctx = click.Context(cli)
        diag = cli.diagnose_commands(ctx)

        conflict = diag.conflicts["shared"]
        assert conflict.winner.source == repr(group_a)

    def test_resolution_order_collection(self):
        """Resolution order reflects source priority."""
        group_a = click.Group("a")

        @group_a.command()
        def alpha():
            pass

        group_b = click.Group("b")

        @group_b.command()
        def beta():
            pass

        @group_b.command()
        def alpha_b():
            pass

        group_b.commands["alpha"] = alpha_b

        cli = click.CommandCollection("cli", sources=[group_a, group_b])
        ctx = click.Context(cli)
        diag = cli.diagnose_commands(ctx)

        # "alpha" appears in both sources, A wins.
        assert diag.resolution_order.index("alpha") >= 0
        assert "beta" in diag.resolution_order

    def test_collection_with_normalization(self):
        """CommandCollection + normalization: both source and
        normalization conflicts detected."""
        group_a = click.Group("a")

        @group_a.command(name="Build")
        def build_a():
            pass

        group_b = click.Group("b")

        @group_b.command(name="build")
        def build_b():
            pass

        cli = click.CommandCollection(
            "cli",
            sources=[group_a, group_b],
            context_settings=dict(token_normalize_func=lambda x: x.lower()),
        )
        ctx = click.Context(cli)
        ctx.token_normalize_func = lambda x: x.lower()
        diag = cli.diagnose_commands(ctx)

        # Both "Build" (source a) and "build" (source b) normalize to
        # "build".
        assert "build" in diag.conflicts
        conflict = diag.conflicts["build"]
        assert len(conflict.entries) == 2
        assert conflict.winner.source == repr(group_a)


# ---------------------------------------------------------------------------
# Shell completion integration
# ---------------------------------------------------------------------------


class TestShellCompletionIntegration:
    """Verify that shell completion still works correctly after the
    refactor to use diagnostics internally."""

    @staticmethod
    def _get_words(cli, args, incomplete):
        from click.shell_completion import ShellComplete

        comp = ShellComplete(cli, {}, cli.name, "_CLICK_COMPLETE")
        completions = comp.get_completions(args, incomplete)
        return [c.value for c in completions]

    def test_basic_completion(self):
        """Completion lists all visible commands."""
        cli = click.Group("cli", commands=[click.Command("x"), click.Command("y")])
        words = self._get_words(cli, [], "")
        assert words == ["x", "y"]

    def test_hidden_commands_excluded_from_completion(self):
        """Hidden commands don't appear in completion."""
        cli = click.Group(
            "cli",
            commands=[
                click.Command("visible"),
                click.Command("hidden", hidden=True),
            ],
        )
        words = self._get_words(cli, [], "")
        assert words == ["visible"]

    def test_completion_with_prefix(self):
        """Completion filters by incomplete prefix."""
        cli = click.Group(
            "cli",
            commands=[
                click.Command("get"),
                click.Command("set"),
                click.Command("go"),
            ],
        )
        words = self._get_words(cli, [], "g")
        assert words == ["get", "go"]

    def test_completion_with_normalization(self):
        """Completion works when token_normalize_func is set."""
        cli = click.Group(
            "cli",
            commands=[click.Command("Foo"), click.Command("bar")],
            context_settings=dict(token_normalize_func=lambda x: x.lower()),
        )
        # Completion should list all commands regardless of normalization.
        words = self._get_words(cli, [], "")
        assert "Foo" in words
        assert "bar" in words

    def test_completion_command_collection(self):
        """Completion for CommandCollection includes source commands."""
        source = click.Group("source", commands=[click.Command("ping")])
        cli = click.CommandCollection(
            "cli",
            sources=[source],
            commands=[click.Command("status")],
        )
        words = self._get_words(cli, [], "")
        assert "ping" in words
        assert "status" in words

    def test_completion_nested_group(self):
        """Completion works for nested groups."""
        cli = click.Group(
            "cli",
            commands=[
                click.Group(
                    "get",
                    commands=[click.Command("full"), click.Command("partial")],
                ),
            ],
        )
        words = self._get_words(cli, ["get"], "")
        assert words == ["full", "partial"]

    def test_completion_regression_no_duplicates(self):
        """CommandCollection completion doesn't produce duplicate names
        when two sources share a command name."""
        group_a = click.Group("a", commands=[click.Command("build")])
        group_b = click.Group("b", commands=[click.Command("build")])

        cli = click.CommandCollection("cli", sources=[group_a, group_b])
        words = self._get_words(cli, [], "")

        # "build" should appear only once (from list_commands dedup).
        assert words.count("build") == 1


# ---------------------------------------------------------------------------
# Data class behavior
# ---------------------------------------------------------------------------


class TestDataClasses:
    def test_command_entry_repr(self):
        entry = CommandEntry(
            name="deploy",
            normalized="deploy",
            command=click.Command("deploy"),
        )
        assert "deploy" in repr(entry)

    def test_command_entry_repr_with_source(self):
        entry = CommandEntry(
            name="deploy",
            normalized="deploy",
            command=click.Command("deploy"),
            source="Group('network')",
        )
        assert "network" in repr(entry)

    def test_command_entry_equality(self):
        cmd = click.Command("deploy")
        a = CommandEntry("deploy", "deploy", cmd)
        b = CommandEntry("deploy", "deploy", cmd)
        assert a == b

    def test_command_entry_inequality(self):
        cmd = click.Command("deploy")
        a = CommandEntry("deploy", "deploy", cmd)
        b = CommandEntry("deploy", "DEPLOY", cmd)
        assert a != b

    def test_command_entry_not_equal_to_other_type(self):
        entry = CommandEntry("x", "x", click.Command("x"))
        assert entry != "not an entry"

    def test_command_conflict_repr(self):
        cmd1 = click.Command("Foo")
        cmd2 = click.Command("foo")
        e1 = CommandEntry("Foo", "foo", cmd1)
        e2 = CommandEntry("foo", "foo", cmd2)
        conflict = CommandConflict("foo", [e1, e2], e1)
        r = repr(conflict)
        assert "foo" in r
        assert "Foo" in r

    def test_group_diagnostic_repr(self):
        diag = GroupDiagnostic(
            group_name="cli",
            entries=[CommandEntry("a", "a", click.Command("a"))],
            conflicts={},
            resolution_order=["a"],
        )
        assert "cli" in repr(diag)
        assert "entries=1" in repr(diag)
        assert "conflicts=0" in repr(diag)


# ---------------------------------------------------------------------------
# Public API export
# ---------------------------------------------------------------------------


class TestPublicAPI:
    def test_exports(self):
        """The diagnostic types are accessible from the click package."""
        assert click.CommandEntry is CommandEntry
        assert click.CommandConflict is CommandConflict
        assert click.GroupDiagnostic is GroupDiagnostic
