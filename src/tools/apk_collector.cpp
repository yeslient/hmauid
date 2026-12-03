// SPDX-License-Identifier: GPL-2.0
#include "apk_collector.hpp"

#include <set>
#include <sys/stat.h>

namespace tosya {
namespace {
/* The layouts that name their apk something no stat guess can predict: an
 * apex module (Foo@1.2.3/Foo.apk), an overlay (Name/NameOverlay.apk), a
 * preinstalled app shipped under its own file name (MIUIScreenRecorder.apk).
 * One readdir answers all three, but only when the choice is unambiguous:
 * exactly one apk, or a base.apk among several. A split-only directory has
 * several parts and no base; naming the package after one part would put the
 * wrong inode in the table, so that one stays unregistered as before. */
struct ApkPath {
  std::filesystem::path path;
  bool complete = true;
};

[[nodiscard]] ApkPath apk_in(const std::filesystem::path &dir) {
  std::error_code ec;
  std::filesystem::directory_iterator it{dir, ec};
  if (ec)
    return {{}, false};
  const std::filesystem::directory_iterator end;
  std::filesystem::path first;
  std::filesystem::path base;
  std::size_t count = 0;
  bool complete = true;
  while (it != end) {
    const auto &entry = *it;
    if (entry.path().extension() == ".apk") {
      std::error_code entry_ec;
      if (!entry.is_regular_file(entry_ec)) {
        if (entry_ec)
          complete = false;
      } else {
        ++count;
        if (count == 1)
          first = entry.path();
        if (entry.path().filename() == "base.apk")
          base = entry.path();
      }
    }
    it.increment(ec);
    if (ec)
      return {{}, false};
  }
  if (!complete)
    return {{}, false};
  if (!base.empty())
    return {base, true};
  if (count == 1)
    return {first, true};
  /* Multiple split files without base.apk, or no APK at all, are not a
   * trustworthy empty result: retain the last published registration. */
  return {{}, false};
}

} // namespace

ApkCollection collect_apks(
    const PackageDb *packages,
    const std::map<std::string, std::uint32_t, std::less<>> &callers,
    std::map<std::string, std::filesystem::path, std::less<>> &code_dirs) {
  ApkCollection result;
  auto &entries = result.entries;
  entries.reserve(callers.size());
  /* One entry per APK file, even when several packages share a code dir. */
  std::set<std::string, std::less<>> seen;

  /*
   * Every installed app, not only the callers: the table is what lets the
   * kernel name an isolated process by the apk it opens, and its host is
   * whatever app spawned it -- a WebView renderer, a renderer service,
   * anything. The callers go in first, so a table that hits the cap still
   * carries the ones the policy needs.
   */
  std::vector<std::pair<std::string, std::uint32_t>> wanted;
  wanted.reserve(packages ? packages->by_name().size() : callers.size());
  for (const auto &[name, uid] : callers)
    wanted.emplace_back(name, uid);
  if (packages) {
    for (const auto &[name, info] : packages->by_name()) {
      if (info.uid < kFirstAppUid || callers.contains(name))
        continue;
      wanted.emplace_back(name, info.uid);
    }
  }

  std::size_t stat_missed = 0;
  for (const auto &[name, uid] : wanted) {
    auto dir = code_dirs.find(name);
    if (dir == code_dirs.end() && packages) {
      /* Not a caller: its directory comes straight from the package database.
       */
      if (const auto own = packages->code_dir_of(name)) {
        code_dirs.insert_or_assign(name, *own);
        dir = code_dirs.find(name);
      }
    }
    if (dir == code_dirs.end()) {
      result.complete = false;
      continue;
    }
    /*
     * The file a child opens first is its own base.apk, and that is the inode
     * whose open the kernel replaces, so the path to it is what goes up. A
     * system app's apk is under /system, an installed one's under /data; both
     * are files with an inode, and which partition it is on no longer matters.
     */
    /* packages.xml also carries a direct Foo.apk path for system packages.
     * Such a path must not become Foo.apk/base.apk. And many system apps name
     * the file after the directory instead of base.apk
     * (Settings/Settings.apk) -- the shipped base.apk-only fallback left
     * every one of them unregistered. */
    std::error_code ec;
    auto apk = dir->second;
    if (!std::filesystem::is_regular_file(apk, ec)) {
      if (ec) {
        ++stat_missed;
        result.complete = false;
        continue;
      }
      const auto base = apk / "base.apk";
      /* Append, not replace_extension: directory names carry dots
       * (com.xiaomi.macro), and replace_extension would cut the last one. */
      const auto named = apk / (apk.filename().string() + ".apk");
      ec.clear();
      if (std::filesystem::is_regular_file(base, ec)) {
        apk = base;
      } else {
        if (ec && ec != std::errc::no_such_file_or_directory) {
          ++stat_missed;
          result.complete = false;
          continue;
        }
        ec.clear();
        if (std::filesystem::is_regular_file(named, ec)) {
          apk = named;
        } else {
          if (ec && ec != std::errc::no_such_file_or_directory) {
            ++stat_missed;
            result.complete = false;
            continue;
          }
          const auto found = apk_in(apk);
          if (!found.complete) {
            ++stat_missed;
            result.complete = false;
            continue;
          }
          apk = found.path;
        }
      }
    }
    /* A directory that still resolves to no apk -- split-only code paths,
     * and directories that vanished between the database read and now. The
     * path to a DIRECTORY is what stat() would happily accept, and the
     * kernel's sweep refuses to arm a directory inode, so a directory entry
     * here is a guaranteed "could not arm" per sweep: skip it with the
     * rest. */
    if (!std::filesystem::is_regular_file(apk, ec)) {
      ++stat_missed;
      result.complete = false;
      continue;
    }
    if (!seen.insert(apk.string()).second)
      continue;
    struct stat info{};
    if (::stat(apk.c_str(), &info) != 0) {
      /* A failed stat makes this scan incomplete; keep the published set
       * until a retry can resolve every requested identity. */
      ++stat_missed;
      result.complete = false;
      continue;
    }
    if (entries.size() >= kApkCollectionLimit) {
      Log::warn("{} apk entries collected; the {} limit left the rest "
                "unregistered",
                entries.size(), kApkCollectionLimit);
      result.complete = false;
      break;
    }
    entries.push_back(ApkEntry{.path = apk.string(),
                               .uid = uid,
                               .dev = static_cast<std::uint32_t>(info.st_dev),
                               .ino = static_cast<std::uint64_t>(info.st_ino)});
  }
  if (stat_missed != 0)
    Log::warn("{} apk file(s) could not be stat'ed; this scan is incomplete; "
              "keeping the last published set until a later sync",
              stat_missed);

  return result;
}

} // namespace tosya
