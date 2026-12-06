#!/usr/bin/env bash
# Ativa/desativa autocomplete de usuario e host/IP pro ssh no zsh.
set -e

ZSHRC="$HOME/.zshrc"
TAG_START="# >>> ssh-complete (gerado por ferramentas-para-profissionais-nada-complicada) >>>"
TAG_END="# <<< ssh-complete <<<"

BLOCK="$TAG_START
autoload -Uz compinit && compinit

zstyle ':completion:*:(ssh|scp|rsync):*' hosts \$(awk '{print \$1}' ~/.ssh/known_hosts 2>/dev/null | sed 's/,.*//' | sort -u)
zstyle ':completion:*:(ssh|scp):*' users \$(awk -F: '\$3>=1000 && \$1!=\"nobody\"{print \$1}' /etc/passwd 2>/dev/null)
$TAG_END"

case "$1" in
  on)
    if grep -qF "$TAG_START" "$ZSHRC" 2>/dev/null; then
      echo "já ativo."
    else
      printf '\n%s\n' "$BLOCK" >> "$ZSHRC"
      echo "ativado. roda: source ~/.zshrc"
    fi
    ;;
  off)
    if grep -qF "$TAG_START" "$ZSHRC" 2>/dev/null; then
      sed -i "/$TAG_START/,/$TAG_END/d" "$ZSHRC"
      echo "desativado. roda: source ~/.zshrc"
    else
      echo "já estava inativo."
    fi
    ;;
  status)
    if grep -qF "$TAG_START" "$ZSHRC" 2>/dev/null; then
      echo "ativo"
    else
      echo "inativo"
    fi
    ;;
  *)
    echo "uso: $0 {on|off|status}"
    exit 1
    ;;
esac
