---
template: home.html
---

# bbcodex

--8<-- "README.md:intro"

## Install

bbcodex needs Python 3.12 or later.

To use the library, add it to your project:

=== "pip"

    ```bash
    pip install bbcodex
    ```

=== "uv"

    ```bash
    uv add bbcodex
    ```

To use the `bbcodex` command, install it as a tool with the `cli` extra, which adds Typer and Rich:

=== "uv"

    ```bash
    uv tool install "bbcodex[cli]"
    ```

=== "pipx"

    ```bash
    pipx install "bbcodex[cli]"
    ```

=== "pip"

    Run this in a virtual environment:

    ```bash
    pip install "bbcodex[cli]"
    ```

To run the command once without installing it, use `uvx --from "bbcodex[cli]" bbcodex`.

--8<-- "README.md:body"

[getting-started]: getting-started.md
[profiles]: guide/profiles.md
[presets]: guide/presets.md
[line-breaks]: guide/presets.md#line-breaks
[configuration]: guide/configuration.md
[cli]: cli.md
[api]: api.md
[limits]: limits.md
[contributing]: contributing.md
[security]: security.md
[phpbb]: guide/profiles.md#built-in-profiles
