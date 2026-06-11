import click


_lower = str.lower


def _noop(ctx=None):
    pass


def _make_group(command_names, hidden=None):
    """Build a Group with dummy commands registered under the given names."""
    grp = click.Group("cli")
    hidden = hidden or set()
    for name in command_names:
        grp.add_command(
            click.Command(name, callback=_noop, hidden=name in hidden)
        )
    return grp


def _ctx(cmd, **kwargs):
    return click.Context(cmd, **kwargs)


# ── Group diagnostics ─────────────────────────────────────────────


def test_group_no_conflicts_no_normalize():
    grp = _make_group(["foo", "bar"])
    ctx = _ctx(grp)
    diag = grp.get_command_diagnostics(ctx)

    assert diag["conflicts"] == []
    assert set(diag["normalized_commands"]) == {"foo", "bar"}
    assert diag["normalized_commands"]["foo"]["resolved_name"] == "foo"
    assert len(diag["normalized_commands"]["foo"]["names"]) == 1


def test_group_no_conflicts_with_normalize():
    grp = _make_group(["foo", "bar"])
    ctx = _ctx(grp, token_normalize_func=_lower)
    diag = grp.get_command_diagnostics(ctx)

    assert diag["conflicts"] == []
    assert set(diag["normalized_commands"]) == {"foo", "bar"}


def test_group_normalization_conflict():
    grp = _make_group(["Get-User", "get-user"])
    ctx = _ctx(grp, token_normalize_func=_lower)
    diag = grp.get_command_diagnostics(ctx)

    assert "get-user" in diag["conflicts"]
    entry = diag["normalized_commands"]["get-user"]
    names = [e["name"] for e in entry["names"]]
    assert "Get-User" in names
    assert "get-user" in names
    assert entry["resolved_name"] == "get-user"


def test_group_no_normalize_func_no_conflict():
    grp = _make_group(["Get-User", "get-user"])
    ctx = _ctx(grp)
    diag = grp.get_command_diagnostics(ctx)

    assert diag["conflicts"] == []
    assert "Get-User" in diag["normalized_commands"]
    assert "get-user" in diag["normalized_commands"]


def test_group_multiple_conflicts():
    grp = _make_group(["A", "a", "B", "b"])
    ctx = _ctx(grp, token_normalize_func=_lower)
    diag = grp.get_command_diagnostics(ctx)

    assert sorted(diag["conflicts"]) == ["a", "b"]


def test_group_hidden_commands_included():
    grp = _make_group(["Get-User", "get-user"], hidden={"Get-User"})
    ctx = _ctx(grp, token_normalize_func=_lower)
    diag = grp.get_command_diagnostics(ctx)

    assert "get-user" in diag["conflicts"]
    names = [e["name"] for e in diag["normalized_commands"]["get-user"]["names"]]
    assert "Get-User" in names


# ── CommandCollection diagnostics ─────────────────────────────────


def test_collection_source_conflict():
    src1 = click.Group("src1")
    src1.add_command(click.Command("deploy", callback=_noop))
    src2 = click.Group("src2")
    src2.add_command(click.Command("deploy", callback=_noop))

    cli = click.CommandCollection("cli", sources=[src1, src2])
    ctx = click.Context(cli)
    diag = cli.get_command_diagnostics(ctx)

    assert "deploy" in diag["conflicts"]
    entry = diag["normalized_commands"]["deploy"]
    sources = [e["source"] for e in entry["names"]]
    assert sources == ["src1", "src2"]
    assert entry["resolved_name"] == "deploy"


def test_collection_self_wins_over_sources():
    src = click.Group("src")
    src.add_command(click.Command("deploy", callback=_noop))

    cli = click.CommandCollection("cli", sources=[src])
    cli.add_command(click.Command("deploy", callback=_noop))
    ctx = click.Context(cli)
    diag = cli.get_command_diagnostics(ctx)

    assert "deploy" in diag["conflicts"]
    entry = diag["normalized_commands"]["deploy"]
    sources = [e["source"] for e in entry["names"]]
    assert None in sources
    assert "src" in sources
    assert entry["resolved_name"] == "deploy"


def test_collection_normalization_across_sources():
    src1 = click.Group("src1")
    src1.add_command(click.Command("Get-User", callback=_noop))
    src2 = click.Group("src2")
    src2.add_command(click.Command("get-user", callback=_noop))

    cli = click.CommandCollection(
        "cli", sources=[src1, src2], context_settings=NORMALIZE_LOWER
    )
    ctx = click.Context(cli)
    diag = cli.get_command_diagnostics(ctx)

    assert "get-user" in diag["conflicts"]
    entry = diag["normalized_commands"]["get-user"]
    names = [e["name"] for e in entry["names"]]
    assert "Get-User" in names
    assert "get-user" in names


def test_collection_no_sources():
    cli = click.CommandCollection("cli")
    cli.add_command(click.Command("foo", callback=_noop))
    ctx = click.Context(cli)
    diag = cli.get_command_diagnostics(ctx)

    assert diag["conflicts"] == []
    assert "foo" in diag["normalized_commands"]


# ── Caching ───────────────────────────────────────────────────────


def test_diagnostics_cached_in_meta():
    grp = _make_group(["foo", "bar"])
    ctx = click.Context(grp)
    first = grp.get_command_diagnostics(ctx)
    second = grp.get_command_diagnostics(ctx)

    assert first is second


# ── resolve_command consistency ───────────────────────────────────


def test_resolve_command_matches_diagnostics():
    grp = _make_group(["Get-User", "get-user"], context_settings=NORMALIZE_LOWER)
    ctx = click.Context(grp)
    diag = grp.get_command_diagnostics(ctx)
    resolved_name = diag["normalized_commands"]["get-user"]["resolved_name"]

    cmd_name, cmd, _ = grp.resolve_command(ctx, ["get-user"])
    assert cmd_name == resolved_name
    assert cmd is not None


# ── Shell completion dedup ────────────────────────────────────────


def test_shell_complete_dedup_with_normalize():
    grp = _make_group(["Get-User", "get-user"], context_settings=NORMALIZE_LOWER)
    ctx = click.Context(grp, info_name="cli", resilient_parsing=True)
    completions = grp.shell_complete(ctx, "")

    values = [c.value for c in completions]
    assert "get-user" in values
    assert "Get-User" not in values


def test_shell_complete_unchanged_without_normalize():
    grp = _make_group(["foo", "bar", "baz"])
    ctx = click.Context(grp, info_name="cli", resilient_parsing=True)
    completions = grp.shell_complete(ctx, "")

    values = [c.value for c in completions]
    assert sorted(values) == ["bar", "baz", "foo"]


def test_shell_complete_collection_dedup():
    src1 = click.Group("src1")
    src1.add_command(click.Command("deploy", callback=_noop))
    src2 = click.Group("src2")
    src2.add_command(click.Command("deploy", callback=_noop))

    cli = click.CommandCollection("cli", sources=[src1, src2])
    ctx = click.Context(cli, info_name="cli", resilient_parsing=True)
    completions = cli.shell_complete(ctx, "")

    values = [c.value for c in completions]
    assert values.count("deploy") == 1
