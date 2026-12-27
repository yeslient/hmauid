// SPDX-License-Identifier: GPL-2.0
// The real Syncer is linked with fake netlink/status/watcher boundaries.
#include "sync.hpp"
#include "status.hpp"
#include "apk_collector.hpp"

#include <algorithm>
#include <cassert>
#include <cstdio>
#include <deque>
#include <fstream>
#include <iostream>
#include <ranges>
#include <string_view>
#include <unistd.h>

namespace fs = std::filesystem;
using namespace tosya;

namespace
{
const fs::path root{ TOSYA_TEST_ROOT };
enum class Reply { Ok, Lost, Refused, BadCount, Failed, NoStatus };
std::deque<Reply> replies;
std::vector<std::vector<ApkEntry>> batches;
std::vector<std::string> events;
std::vector<Pairs> policies;
std::vector<std::vector<HiddenName>> names;
std::vector<std::string> displays;
kaux_status current_status{};
bool status_missing;
unsigned retries;
bool policy_accept = true, token_accept = true, names_accept = true;

Config once_config()
{
	Config config;
	config.once = true;
	return config;
}

void write(const fs::path &path, std::string_view value = "apk")
{
	fs::create_directories(path.parent_path());
	std::ofstream stream{ path };
	stream << value;
}

void reset()
{
	replies.clear();
	batches.clear();
	events.clear();
	policies.clear();
	names.clear();
	displays.clear();
	current_status = {};
	status_missing = false;
	retries = 0;
	policy_accept = token_accept = names_accept = true;
}

void trace(std::string_view scenario)
{
	std::cout << scenario << ':';
	for (const auto &event : events)
		std::cout << ' ' << event;
	for (const auto &batch : batches)
		for (const auto &entry : batch)
			std::cout << ' ' << (entry.action ? "DEL" : "ADD")
				  << '/' << entry.uid << '/'
				  << fs::path{ entry.path }.filename().string();
	std::cout << " retry=" << retries << '\n';
}

void apk_state_machine()
{
	reset();
	Syncer sync{ once_config() };
	write(root / "a/base.apk");
	write(root / "b/base.apk");
	sync.callers_ = { { "a", 10001 }, { "b", 10002 } };
	sync.code_dirs_ = { { "a", root / "a" }, { "b", root / "b" } };
	assert(sync.publish_code_dirs());
	assert(batches.size() == 1 && batches[0].size() == 2);
	assert(sync.publish_code_dirs() && batches.size() == 1);
	trace("initial-and-unchanged");

	reset();
	sync.callers_["a"] = 10003;
	replies = { Reply::Lost };
	assert(!sync.publish_code_dirs());
	assert(batches.size() == 1 && batches[0][0].action == 1);
	assert(retries == 1);
	assert(sync.publish_code_dirs());
	assert(batches.size() == 3 && batches[1][0].action == 1 &&
	       batches[2][0].action == 0 && batches[2][0].uid == 10003);
	trace("lost-delete-before-replacement");

	reset();
	Syncer lost{ once_config() };
	lost.callers_ = sync.callers_;
	lost.code_dirs_ = sync.code_dirs_;
	replies = { Reply::Lost };
	assert(!lost.publish_code_dirs());
	lost.callers_.clear();
	assert(lost.publish_code_dirs());
	assert(batches.size() == 2 && batches[1].size() == 2);
	assert(std::ranges::all_of(batches[1], [](const auto &e) {
		return e.action == 1;
	}));
	trace("lost-add-then-config-removal");

	for (const auto failure :
	     { Reply::Refused, Reply::Lost, Reply::BadCount, Reply::Failed,
	       Reply::NoStatus }) {
		reset();
		Syncer recovering{ once_config() };
		recovering.callers_ = sync.callers_;
		recovering.code_dirs_ = sync.code_dirs_;
		replies = { Reply::Lost };
		assert(!recovering.publish_code_dirs());
		reset();
		replies = { failure, Reply::Ok };
		assert(!recovering.publish_code_dirs());
		const bool continues = failure == Reply::Refused ||
				       failure == Reply::Failed;
		assert(batches.size() == (continues ? 2u : 1u));
		assert(retries == 1);
		assert(!displays.empty());
		if (!continues)
			assert(displays.back() ==
			       "kernel unreachable, apk update pending");
		else
			assert(displays.back().ends_with("apk retry pending"));
		replies.clear();
		assert(recovering.publish_code_dirs());
		trace("recover-" + std::to_string(static_cast<int>(failure)));
	}
}

void apk_paths()
{
	reset();
	Syncer sync{ once_config() };
	write(root / "direct.apk");
	write(root / "Named/Named.apk");
	write(root / "odd/One.apk");
	write(root / "split/split_a.apk");
	write(root / "split/split_b.apk");
	sync.callers_ = { { "direct", 10001 }, { "named", 10002 },
			  { "odd", 10003 },    { "split", 10004 },
			  { "alias", 10001 },  { "gone", 10005 } };
	sync.code_dirs_ = {
		{ "direct", root / "direct.apk" }, { "named", root / "Named" },
		{ "odd", root / "odd" },	   { "split", root / "split" },
		{ "alias", root / "direct.apk" },  { "gone", root / "absent" }
	};
	const auto scan = collect_apks(nullptr, sync.callers_, sync.code_dirs_);
	assert(!scan.complete && scan.entries.size() == 3);
	assert(!sync.publish_code_dirs());
	assert(batches.empty() && retries == 1);
	// Once the input no longer requests unresolved paths, the same valid
	// direct, named and single-APK layouts publish with alias deduplication.
	sync.callers_.erase("split");
	sync.callers_.erase("gone");
	assert(sync.publish_code_dirs());
	assert(batches.size() == 1 && batches[0].size() == 3);
	trace("apk-resolution-and-dedup");
}

void package_xml(bool extra = false)
{
	std::string xml = "<packages>";
	for (const auto &[name, uid] :
	     std::vector<std::pair<std::string, unsigned>>{
		     { "com.example.caller", 10001 },
		     { "com.example.target", 10002 },
		     { "com.example.alias", 10002 } }) {
		auto path = root / name / "base.apk";
		write(path);
		xml += "<package name=\"" + name + "\" userId=\"" +
		       std::to_string(uid) + "\" codePath=\"" + path.string() +
		       "\"/>";
	}
	if (extra) {
		write(root / "new/base.apk");
		xml += "<package name=\"com.example.new\" userId=\"10003\" codePath=\"" +
		       (root / "new").string() + "\"/>";
	}
	write(root / "packages.xml", xml + "</packages>");
}

std::string sync_log(Syncer &sync);

// Compare the entire warning payload: missing=10 must not pass as missing=1.
bool scan_summary_is(std::string_view log, std::string_view expected)
{
	constexpr std::string_view marker = "] ! APK scan issues: ";
	bool found = false;
	for (auto part : log | std::views::split('\n')) {
		const std::string_view line{ part };
		const auto end = line.find(']');
		if (!line.starts_with("[sync-tool ") || end == line.npos ||
		    !line.substr(end).starts_with(marker))
			continue;
		if (found || line.substr(end + marker.size()) != expected)
			return false;
		found = true;
	}
	return found;
}

void incomplete_apk_scan_preserves_published_set()
{
	reset();
	fs::remove_all(root / "users");
	fs::create_directories(root / "users/0");
	write(root / "state/token", std::string(16, 't'));
	write(root / "config.json", R"({"configVersion":4,"scope":{
"com.example.caller":{"extraAppList":["com.example.target"]}}})");
	package_xml();
	Syncer sync{ once_config() };
	sync.sync_now();
	assert(sync.sync_ok_ && batches.size() == 1 &&
	       batches.front().size() == 3);

	reset();
	// PackageDb normalizes base.apk to its parent. A missing directory
	// and an existing directory without any APK are different failures.
	const auto missing = root / "com.example.target";
	const auto held = root / "held-dir";
	fs::rename(missing, held);
	const auto missing_log = sync_log(sync);
	assert(scan_summary_is(missing_log, "missing=1"));
	assert(!missing_log.contains(missing.string()));
	assert(!sync.sync_ok_ && retries == 1 && batches.empty());

	reset();
	fs::create_directory(missing);
	const auto empty_log = sync_log(sync);
	assert(scan_summary_is(empty_log, "no_apk=1"));
	assert(!empty_log.contains(missing.string()));
	assert(!sync.sync_ok_ && retries == 1 && batches.empty());

	reset();
	write(missing / "a.apk");
	write(missing / "b.apk");
	const auto split_log = sync_log(sync);
	assert(scan_summary_is(split_log, "ambiguous=1"));
	assert(!split_log.contains(missing.string()));
	assert(!sync.sync_ok_ && retries == 1 && batches.empty());
	fs::remove_all(missing);

	reset();
	fs::rename(held, missing);
	sync.sync_now();
	assert(sync.sync_ok_ && batches.empty());
	trace("incomplete-apk-scan-keeps-confirmed-set");
}

void orchestration()
{
	reset();
	fs::create_directories(root / "users/0");
	fs::create_directories(root / "users/999");
	// Make the token deterministic and keep this test independent of /dev/urandom.
	write(root / "state/token", std::string(16, 't'));
	write(root / "config.json", R"({"configVersion":4,"scope":{
"com.example.caller":{"extraAppList":["com.example.target"]}}})");
	package_xml();
	Syncer sync{ once_config() };
	sync.sync_now();
	assert(sync.sync_ok_ && policies.size() == 1 && names.size() == 1);
	assert((policies[0] ==
		Pairs{ { 10001, 10002 }, { 99910001, 99910002 } }));
	assert(names[0].size() ==
	       2); // shared UID expands to both package names
	assert((events == std::vector<std::string>{ "policy", "status", "token",
						    "names", "add", "status",
						    "status" }));
	trace("startup-policy-token-names-apks");
	const auto policy = sync.pushed_;
	reset();
	sync.sync_now();
	assert(sync.sync_ok_ && policies.empty() && names.empty() &&
	       batches.empty());
	trace("unchanged-pass");

	write(root / "hint/base.apk");
	sync.code_dirs_["com.example.caller"] = root / "hint";
	sync.sync_now();
	assert(sync.code_dirs_.at("com.example.caller") == root / "hint");
	trace("early-path-hint-survives");
	reset();
	package_xml(true);
	sync.sync_now();
	assert(sync.sync_ok_ && policies.empty() && names.empty());
	assert(!batches.empty());
	assert(sync.code_dirs_.at("com.example.caller") != root / "hint");
	trace("unchanged-names-new-apk-and-snapshot");

	reset();
	write(root / "config.json", "{");
	sync.sync_now();
	assert(!sync.sync_ok_ && sync.pushed_ == policy && policies.empty());
	assert(retries == 1 && batches.empty());
	trace("invalid-input-keeps-policy");
	write(root / "config.json", R"({"configVersion":4,"scope":{}})");
	sync.sync_now();
	assert(!policies.empty() && policies.back().empty());
	trace("empty-config-clears-policy");
}

void failure_boundaries()
{
	const auto config = R"({"configVersion":4,"scope":{
"com.example.caller":{"extraAppList":["com.example.target"]}}})";
	for (unsigned stream = 0; stream < 3; ++stream) {
		reset();
		package_xml();
		write(root / "config.json", config);
		Syncer sync{ once_config() };
		policy_accept = stream != 0;
		token_accept = stream != 1;
		names_accept = stream != 2;
		sync.sync_now();
		assert(!sync.sync_ok_ && batches.empty() && retries == 1);
		assert(sync.policy_pushed_ == (stream != 0));
		assert(!sync.names_pushed_ && !sync.pushed_token_);
		if (stream == 0)
			assert((events ==
				std::vector<std::string>{ "policy" }));
		else if (stream == 1)
			assert((events == std::vector<std::string>{ "policy",
								    "status",
								    "token" }));
		else
			assert((events ==
				std::vector<std::string>{ "policy", "status",
							  "token", "names" }));
		trace("failed-stream-" + std::to_string(stream));
		reset();
		sync.sync_now();
		assert(sync.sync_ok_ && sync.names_pushed_ &&
		       sync.pushed_token_);
		assert(policies.size() == (stream == 0 ? 1u : 0u));
		assert(names.size() == 1 && !batches.empty());
	}

	reset();
	Syncer sync{ once_config() };
	sync.sync_now();
	const auto confirmed = sync.pushed_;
	reset();
	fs::remove(root / "config.json");
	sync.sync_now();
	assert(!sync.sync_ok_ && sync.pushed_ == confirmed && retries == 1);
	assert(policies.empty() && batches.empty());
	trace("missing-config-keeps-policy");
	write(root / "config.json", config);
	reset();
	write(root / "packages.xml", "<");
	sync.sync_now();
	assert(!sync.sync_ok_ && sync.pushed_ == confirmed && retries == 1);
	assert(policies.empty() && batches.empty());
	trace("torn-package-snapshot-keeps-policy");
	package_xml();
	reset();
	fs::rename(root / "users", root / "users-offline");
	sync.sync_now();
	fs::rename(root / "users-offline", root / "users");
	assert(!sync.sync_ok_ && sync.pushed_ == confirmed && retries == 1);
	assert(policies.empty() && batches.empty());
	trace("missing-user-list-keeps-policy");

	reset();
	fs::remove(root / "state/token");
	fs::create_directory(root / "state/token");
	Syncer missing_token{ once_config() };
	missing_token.sync_now();
	// Preserve current semantics: token failure schedules a retry but permits APK work.
	assert(retries == 1 && names.empty() && !batches.empty());
	assert(missing_token.sync_ok_ && !missing_token.names_pushed_);
	trace("missing-token-still-processes-apks");
	fs::remove(root / "state/token");
	write(root / "state/token", std::string(16, 't'));

	reset();
	write(root / "config.json", R"({"configVersion":4,"scope":{}})");
	Syncer empty{ once_config() };
	empty.sync_now();
	assert(empty.sync_ok_ && policies.size() == 1 &&
	       policies.front().empty());
	trace("new-daemon-publishes-empty-policy");
}

void uncertain_rule_ack_recovery()
{
	const auto config_a = R"({"configVersion":4,"scope":{
"com.example.caller":{"extraAppList":["com.example.target"]}}})";
	const auto config_b = R"({"configVersion":4,"scope":{
"com.example.caller":{"extraAppList":["com.example.new"]}}})";
	fs::create_directories(root / "users/0");
	fs::create_directories(root / "users/999");
	write(root / "state/token", std::string(16, 't'));

	reset();
	package_xml();
	write(root / "config.json", config_a);
	Syncer policy_sync{ once_config() };
	policy_sync.sync_now();
	const auto policy_a = policy_sync.pushed_;
	assert(policy_sync.policy_pushed_ && !policy_a.empty());

	reset();
	package_xml(true);
	write(root / "config.json", config_b);
	policy_accept =
		false; // The fake kernel applies B, but its END ACK is lost.
	policy_sync.sync_now();
	assert(!policy_sync.policy_pushed_ && policies.size() == 1 &&
	       policies.front() != policy_a);
	reset();
	package_xml();
	write(root / "config.json", config_a);
	policy_sync.sync_now();
	assert(policy_sync.policy_pushed_ && policies.size() == 1 &&
	       policies.front() == policy_a);
	trace("lost-policy-ack-then-revert-republishes");

	reset();
	package_xml();
	write(root / "config.json", config_a);
	Syncer names_sync{ once_config() };
	names_sync.sync_now();
	assert(names_sync.names_pushed_ && names_sync.pushed_token_);

	reset();
	package_xml(true);
	write(root / "config.json", config_b);
	names_accept = false; // Names END may apply despite the lost reply.
	names_sync.sync_now();
	assert(!names_sync.names_pushed_ && !names_sync.pushed_token_ &&
	       names.size() == 1);
	reset();
	package_xml();
	write(root / "config.json", config_a);
	names_sync.sync_now();
	assert(names_sync.names_pushed_ && names_sync.pushed_token_ &&
	       names.size() == 1 && names.front().size() == 2);
	trace("lost-names-ack-then-revert-republishes");
}

void same_count_user_replacement_refreshes()
{
	reset();
	fs::remove_all(root / "users");
	fs::create_directories(root / "users/0");
	fs::create_directories(root / "users/999");
	write(root / "state/token", std::string(16, 't'));
	write(root / "config.json", R"({"configVersion":4,"scope":{
"com.example.caller":{"extraAppList":["com.example.target"]}}})");
	package_xml();
	Syncer sync{ once_config() };
	sync.sync_now();
	assert((sync.names_pushed_ &&
		*sync.users_seen_ == std::vector<std::uint32_t>{ 0, 999 }));

	reset();
	fs::remove(root / "users/999");
	fs::create_directories(root / "users/10");
	sync.sync_now();
	assert(std::ranges::count(events, "refresh") == 1);
	assert((sync.pushed_ ==
		Pairs{ { 10001, 10002 }, { 1010001, 1010002 } }));
	assert((*sync.users_seen_ == std::vector<std::uint32_t>{ 0, 10 }));
	trace("same-count-user-replacement-refreshes");
	fs::remove(root / "users/10");
	fs::create_directories(root / "users/999");
}

void early_install_event()
{
	reset();
	package_xml();
	write(root / "config.json", R"({"configVersion":4,"scope":{
"com.example.caller":{"extraAppList":["com.example.target"]}}})");
	Syncer sync{ once_config() };
	sync.sync_now();
	const auto hint = root / "app/~~early/com.example.caller-new";
	write(hint / "base.apk");
	reset();
	sync.handle_packages({ "~~early" });
	assert(sync.code_dirs_.at("com.example.caller") == hint);
	assert(batches.size() == 2 && batches[0][0].action == 1 &&
	       batches[1][0].path == (hint / "base.apk").string());
	sync.sync_now();
	assert(sync.code_dirs_.at("com.example.caller") == hint);
	trace("precommit-install-event-retains-path");

	reset();
	Syncer throttled{ Config{} };
	throttled.last_pass_start_ = std::chrono::steady_clock::now();
	throttled.sync_now();
	assert(events.empty() && retries == 1);
	trace("throttled-pass-arms-retry");
}

std::string sync_log(Syncer &sync)
{
	std::fflush(stderr);
	FILE *capture = std::tmpfile();
	assert(capture != nullptr);
	const int saved = dup(STDERR_FILENO);
	assert(saved >= 0);
	const int redirected = dup2(fileno(capture), STDERR_FILENO);
	assert(redirected >= 0);
	sync.sync_now();
	std::fflush(stderr);
	const int restored = dup2(saved, STDERR_FILENO);
	assert(restored >= 0);
	close(saved);
	std::rewind(capture);
	std::string log;
	char buffer[1024];
	while (const auto size = std::fread(buffer, 1, sizeof(buffer), capture))
		log.append(buffer, size);
	assert(!std::ferror(capture));
	std::fclose(capture);
	return log;
}

void detail_logging()
{
	fs::create_directories(root / "users/0");
	fs::create_directories(root / "users/999");
	write(root / "state/token", std::string(16, 't'));
	package_xml();
	Syncer sync{ once_config() };
	const Pairs expected{ { 10001, 10002 }, { 99910001, 99910002 } };
	// The same daemon must pick up toggles without republishing unchanged data.
	for (const auto &[field, enabled] :
	     std::vector<std::pair<std::string_view, bool>>{
		     { "", false },
		     { R"("detailLog":false,)", false },
		     { R"("detailLog":true,)", true },
		     { R"("detailLog":false,)", false },
		     { R"("detailLog":true,)", true },
		     { R"("detailLog":"true",)", false },
		     { R"("detailLog":null,)", false },
		     { R"("detailLog":1,)", false } }) {
		reset();
		const bool first = !sync.policy_pushed_;
		write(root / "config.json",
		      std::string{ "{" } + std::string{ field } +
			      R"("configVersion":4,"scope":{
"com.example.caller":{"extraAppList":["com.example.target"]}}})");
		const auto log = sync_log(sync);
		assert(log.contains("  com.example.caller: 1 pair(s) (") ==
		       enabled);
		assert(log.contains("1 caller(s), 1 pair(s)"));
		/* With the detail lines off, the summary explains why -- every
		 * sync, not once, so an empty-looking log stays explainable. */
		assert(log.contains("per-caller detail is off") == !enabled);
		assert(log.contains("registered 3 app apk(s),"));
		if (enabled) {
			const auto again = sync_log(sync);
			assert(!again.contains("  com.example.caller:"));
			assert(again.contains("1 unchanged detail(s) omitted"));
			assert(again.contains("1 caller(s), 1 pair(s)"));
			assert(again.contains("registered 3 app apk(s),"));
			// A different description with the same pair count must print.
			write(root / "config.json",
			      R"({"detailLog":true,"configVersion":4,"scope":{
"com.example.caller":{"excludeSystemApps":true,"extraAppList":["com.example.target"]}}})");
			const auto changed = sync_log(sync);
			assert(changed.contains(
				"  com.example.caller: 1 pair(s) ("));
			assert(changed.contains("excludeSystemApps"));
			assert(!changed.contains(
				"unchanged detail(s) omitted"));
		}
		assert(sync.sync_ok_ && retries == 0 &&
		       sync.pushed_ == expected);
		if (first) {
			assert(policies.size() == 1 && policies[0] == expected);
			assert(names.size() == 1 && names[0].size() == 2);
			assert(batches.size() == 1 && batches[0].size() == 3);
		} else {
			assert(policies.empty() && names.empty() &&
			       batches.empty());
		}
	}
	reset();
	write(root / "config.json", "{");
	assert(sync_log(sync).contains("! cannot parse"));
	assert(!sync.sync_ok_ && retries == 1 && sync.pushed_ == expected);
	trace("detail-log-toggle-preserves-policy-summary-and-warnings");
}
} // namespace

namespace tosya
{
bool NetlinkClient::push(std::span<const Pair> value)
{
	events.emplace_back("policy");
	policies.emplace_back(value.begin(), value.end());
	return policy_accept;
}
bool NetlinkClient::push_names(std::span<const HiddenName> value)
{
	events.emplace_back("names");
	names.emplace_back(value.begin(), value.end());
	return names_accept;
}
bool NetlinkClient::push_token(std::span<const std::uint32_t, 4>)
{
	events.emplace_back("token");
	return token_accept;
}
bool NetlinkClient::refresh()
{
	events.emplace_back("refresh");
	return true;
}
bool NetlinkClient::push_apks(std::span<const ApkEntry> value)
{
	batches.emplace_back(value.begin(), value.end());
	events.emplace_back(value.front().action ? "drop" : "add");
	auto reply = Reply::Ok;
	if (!replies.empty()) {
		reply = replies.front();
		replies.pop_front();
	}
	refused_ = reply == Reply::Refused;
	status_missing = reply == Reply::NoStatus;
	current_status.apk_offered = value.size() + (reply == Reply::BadCount);
	current_status.apk_failed = reply == Reply::Failed;
	return reply != Reply::Lost && reply != Reply::Refused;
}
std::optional<kaux_status> NetlinkClient::status()
{
	events.emplace_back("status");
	if (status_missing)
		return std::nullopt;
	return current_status;
}
void Watcher::arm_retry()
{
	++retries;
}
fs::path module_dir()
{
	return root;
}
void report_status(std::string_view value)
{
	displays.emplace_back(value);
}
DeviceGeometry read_device_config()
{
	return {};
}
} // namespace tosya

int main()
{
	// Failure cases deliberately leave malformed inputs; every run starts fresh.
	fs::remove_all(root);
	fs::create_directories(root);
	apk_state_machine();
	apk_paths();
	incomplete_apk_scan_preserves_published_set();
	orchestration();
	failure_boundaries();
	uncertain_rule_ack_recovery();
	same_count_user_replacement_refreshes();
	early_install_event();
	detail_logging();
	std::cout << "sync flow: passed\n";
}
