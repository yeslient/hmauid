// SPDX-License-Identifier: GPL-2.0
#include "status.hpp"

#include <cassert>
#include <filesystem>
#include <fstream>
#include <iterator>
#include <string>

namespace fs = std::filesystem;

int main()
{
	const auto dir = tosya::module_dir();
	const auto prop = dir / "module.prop";
	assert(!fs::exists(prop));
	const std::string original =
		"id=status-test\nname=Test\ndescription=Original description\n";
	{
		std::ofstream out(prop);
		out << original;
	}
	const auto stale = dir / "module.prop.tmp";
	{
		std::ofstream out(stale);
		out << "unrelated temporary file";
	}
	tosya::report_status("ready");
	const auto read = [&] {
		std::ifstream in(prop);
		return std::string(std::istreambuf_iterator<char>{ in }, {});
	};
	assert(read() ==
	       "id=status-test\nname=Test\ndescription=[ready] Original description\n");
	assert((fs::status(prop).permissions() & fs::perms::mask) ==
	       (fs::perms::owner_read | fs::perms::owner_write |
		fs::perms::group_read | fs::perms::others_read));
	tosya::report_status("updated");
	assert(read().find("description=[updated] Original description\n") !=
	       std::string::npos);
	tosya::report_status("");
	assert(read() == original);
	{
		std::ifstream in(stale);
		std::string line;
		std::getline(in, line);
		assert(line == "unrelated temporary file");
	}
	for (const auto &entry : fs::directory_iterator(dir))
		assert(!entry.path().filename().string().starts_with(
			"module.prop.tmp."));
	fs::remove(prop);
	fs::remove(stale);
}
