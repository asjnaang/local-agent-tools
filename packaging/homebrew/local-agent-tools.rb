# Formula for a personal tap. Copy it to Formula/local-agent-tools.rb in the repo
# asjnaang/homebrew-tap, then: brew install asjnaang/tap/local-agent-tools
# Before each release, run packaging/homebrew/release.sh VERSION to fill in url and sha256.
class LocalAgentTools < Formula
  desc "Local tools that keep coding agents' context small, with benchmarks to prove it"
  homepage "https://github.com/asjnaang/local-agent-tools"
  url "https://github.com/asjnaang/local-agent-tools/archive/refs/tags/v0.1.0.tar.gz"
  sha256 "0000000000000000000000000000000000000000000000000000000000000000"
  license "MIT"
  head "https://github.com/asjnaang/local-agent-tools.git", branch: "main"

  depends_on arch: :arm64
  depends_on :macos
  depends_on "uv"

  def install
    libexec.install Dir["*"]
    (bin/"local-agent-tools").write_env_script libexec/"packaging/homebrew/local-agent-tools",
                                               LAT_ROOT:    opt_libexec,
                                               LAT_VERSION: version.to_s
  end

  def caveats
    <<~EOS
      Homebrew only copied the files. To install the commands and skills and connect
      your coding agents (this writes to your home folder), run:
        local-agent-tools plan     # preview, writes nothing
        local-agent-tools setup
      After `brew upgrade local-agent-tools`, run `local-agent-tools setup` again.
    EOS
  end

  test do
    assert_match version.to_s, shell_output("#{bin}/local-agent-tools --version")
    assert_match "setup", shell_output("#{bin}/local-agent-tools help")
  end
end
