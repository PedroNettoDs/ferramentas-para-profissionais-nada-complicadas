"""
Script para conectar a uma VPN usando o comando nmcli.
Aceita o nome da conexão como argumento.
"""
import argparse
import subprocess
import sys

def conectar_vpn(nome_conexao):
    try:
        # Comando nmcli para conectar
        resultado = subprocess.run(
            ["nmcli", "con", "up", nome_conexao],
            capture_output=True,
            text=True,
            check=True
        )
        print(f"Sucesso: {resultado.stdout.strip()}")
    except subprocess.CalledProcessError as e:
        print(f"Erro ao conectar: {e.stderr.strip()}")
        sys.exit(1)

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Conecta a uma VPN via nmcli.")
    parser.add_argument("conexao", help="Nome da conexão VPN (ex: 'VPN', 'WireGuard', 'ProtonVPN')")
    args = parser.parse_args()
    
    conectar_vpn(args.conexao)
