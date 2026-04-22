{ pkgs ? import <nixpkgs> {} }:

pkgs.mkShell {
  buildInputs = [
    pkgs.python313
    pkgs.uv
    pkgs.nodejs_22
  ];

  shellHook = ''
    export PYTHONDONTWRITEBYTECODE=1
    export UV_PYTHON=${pkgs.python313}/bin/python3.13
  '';
}
