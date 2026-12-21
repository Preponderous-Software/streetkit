// An HttpTransport that serves the files of a folder, as a web server pointed at it would, and answers Pending a few
// times first, as a download does. For tests; the URLs are `<base>/<path>`.
#pragma once

#include <filesystem>
#include <fstream>
#include <iterator>
#include <map>
#include <string>

#include "http_transport.h"

class DirectoryHttpTransport : public streetkit::v2::HttpTransport {
public:
    DirectoryHttpTransport(std::filesystem::path folder, std::string base, int delay)
        : folder_(std::move(folder)), base_(std::move(base)), delay_(delay) {}

    streetkit::v2::Fetch get(const std::string& url, std::vector<char>& body, std::string* error = nullptr) override {
        using streetkit::v2::Fetch;
        if (url.compare(0, base_.size(), base_) != 0) return fail(error, "not under the base URL: " + url);
        if (asked_[url]++ < delay_) return Fetch::Pending;
        asked_.erase(url);   // a response is handed over once
        std::ifstream in(folder_ / url.substr(base_.size() + 1), std::ios::binary);   // past the slash
        if (!in) return fail(error, url + ": HTTP 404");
        body.assign(std::istreambuf_iterator<char>(in), std::istreambuf_iterator<char>());
        ++served_;
        return Fetch::Ready;
    }

    int served() const { return served_; }

private:
    static streetkit::v2::Fetch fail(std::string* error, const std::string& why) {
        if (error) *error = why;
        return streetkit::v2::Fetch::Failed;
    }

    std::filesystem::path folder_;
    std::string base_;
    int delay_, served_ = 0;
    std::map<std::string, int> asked_;
};
