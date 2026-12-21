// HttpTransport for the browser build: Emscripten's fetch API, which hands the request to the page's own fetch, so the
// browser's HTTP cache applies (the immutable files of HttpTileSource are cached for good). Needs `-sFETCH` when linking,
// which linking the streetkit target adds under Emscripten.
//
// Requests are never cancelled; a response nobody asks for again is held until the transport is destroyed. It must outlive
// the requests it started, so a game keeps one for the whole run.
#pragma once

#ifdef __EMSCRIPTEN__

#include <emscripten/fetch.h>

#include <cstring>
#include <map>

#include "http_transport.h"

namespace streetkit::v2 {

class EmscriptenFetchTransport : public HttpTransport {
public:
    Fetch get(const std::string& url, std::vector<char>& body, std::string* error = nullptr) override {
        auto found = requests_.find(url);
        if (found == requests_.end()) {
            start(url, requests_[url]);
            return Fetch::Pending;
        }
        Request& request = found->second;
        if (request.state == State::Loading) return Fetch::Pending;
        const bool ok = request.state == State::Done;
        if (ok) body = std::move(request.body);
        else if (error) *error = request.error;
        requests_.erase(found);
        return ok ? Fetch::Ready : Fetch::Failed;
    }

private:
    enum class State { Loading, Done, Failed };
    struct Request {
        State state = State::Loading;
        std::vector<char> body;
        std::string error;
    };

    // std::map nodes do not move, so the callbacks may keep the Request's address until the response is in.
    static void start(const std::string& url, Request& request) {
        emscripten_fetch_attr_t attr;
        emscripten_fetch_attr_init(&attr);
        std::strcpy(attr.requestMethod, "GET");
        attr.attributes = EMSCRIPTEN_FETCH_LOAD_TO_MEMORY;
        attr.userData = &request;
        attr.onsuccess = [](emscripten_fetch_t* fetch) {
            Request& r = *static_cast<Request*>(fetch->userData);
            r.body.assign(fetch->data, fetch->data + fetch->numBytes);
            r.state = State::Done;
            emscripten_fetch_close(fetch);
        };
        attr.onerror = [](emscripten_fetch_t* fetch) {
            Request& r = *static_cast<Request*>(fetch->userData);
            r.error = std::string(fetch->url) + ": HTTP " + std::to_string(fetch->status);
            r.state = State::Failed;
            emscripten_fetch_close(fetch);
        };
        emscripten_fetch(&attr, url.c_str());
    }

    std::map<std::string, Request> requests_;
};

}  // namespace streetkit::v2

#endif
