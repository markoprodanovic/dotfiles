# Dotfiles

![Rex running Neovim, btop, a shell, Claude Code and the file browser](assets/banner.png)

Personal config files for:

- Rex terminal multiplexer
- Ghostty terminal
- tmux
- Starship prompt
- Sesh session manager
- Neovim | [LazyVim](https://www.lazyvim.org/), with [generated dashboard art](tattoo/README.md)
- LazyGit

## Installation

Clone the repo and run the install script:

```bash
./install.sh
```

You'll be prompted to identify if this is a work or personal machine. This determines which sesh sessions are available (stored in `machine_type`).

## Machine-Specific Sessions

Sesh sessions are configured per machine type:

- `sesh-work.toml` - Work laptop sessions (magento-main, magento-cloud, etc.)
- `sesh-personal.toml` - Personal laptop sessions (vek-moderne-arhitekture, etc.)

To change machine type, edit `machine_type` and run `./install.sh` again.
