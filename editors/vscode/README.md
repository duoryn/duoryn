# Duoryn for VS Code

Errors while you type, completion, documentation, signature help, definitions, references, renaming in every file, an outline, formatting and colours for `.duo` files and for Duoryn in Markdown. Everything comes from the language server inside the compiler, `duoryn lsp`.

## Install

Download `duoryn-0.10.0.vsix` from the [releases](https://github.com/duoryn/duoryn/releases), or make it with `python3 editors/vscode/package.py build`.

```sh
code --install-extension duoryn-0.10.0.vsix
```

The compiler must be on the `PATH`, or set `duoryn.path` in the user settings to its full path. A workspace cannot change this setting, and entries of the `PATH` that are no full paths, such as `.`, are left out. So opening a foreign folder never starts a program from it.

The compiler runs on Linux x86-64. On Windows and macOS open the folder in WSL, in a container or over SSH. VS Code then runs the extension over there.

## Commands

| Command | Meaning |
| --- | --- |
| Duoryn: Run this program | `duoryn run` with the file of the editor, in the terminal |
| Duoryn: Run the tests of this file | `duoryn test` with it |
| Duoryn: Restart the language server | Needed after an update of the compiler |

To format when you save, set `"editor.formatOnSave": true`.

## Test

```sh
python3 -B editors/vscode/test.py PATH/VSCode-linux-x64/code
```

This installs the packed extension into an empty profile and uses every part of it in a real VS Code, without a display with `xvfb-run`. Then it opens a folder that brings its own program `duoryn`, and checks that nothing starts it.
