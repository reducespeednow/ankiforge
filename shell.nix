{
  withClaude ? false,
}:
let
  pkgs = import <nixpkgs> {
    config.allowUnfreePredicate = pkg: builtins.elem (pkgs.lib.getName pkg) [ "claude-code" ];
  };

  tesseract = pkgs.tesseract.override {
    enableLanguages = [
      "eng"
      "jpn"
      "rus"
    ];
  };

  python = pkgs.python3.withPackages (ps: [
    ps.genanki
    ps.google-genai
    ps.pillow
    ps.python-dotenv
    ((ps.pytesseract.override { inherit tesseract; }).overridePythonAttrs { doCheck = false; })
  ]);
in
pkgs.mkShell {
  packages = [ python ] ++ pkgs.lib.optional withClaude pkgs.claude-code;
}
