void compile_table(const json& c) {
    const auto start = Clock::now();
    const fs::path out = c.at("output_dir"), source = c.at("events");
    fresh_dir(out);
    const size_t nbase = c.at("base_n");
    const int cap = c.at("capacity");
    const auto labels = read_raw<int32_t>(c.at("hubs").get<std::string>());
    const auto targets = read_raw<int32_t>(source/"token_targets.i32");
    const auto queries = read_raw<int32_t>(source/"token_queries.i32");
    const auto routes = read_raw<int32_t>(source/"routes.i32");
    require(targets.size() == queries.size() && routes.size()%3 == 0 && (cap>=8 && cap<=128),
            "compiler input shape");
    std::map<int32_t, int32_t> slots;
    for (size_t i = 0; i < labels.size(); ++i)
        require(labels[i] >= 0 && size_t(labels[i]) < nbase && slots.emplace(labels[i], i).second,
                "distinct valid hub labels");
    std::vector<std::array<int32_t,3>> route_slots(routes.size()/3);
    for (size_t i = 0; i < route_slots.size(); ++i) {
        for (int j = 0; j < 3; ++j) route_slots[i][j] = slots.at(routes[3*i+j]);
        const auto [a,b,c] = route_slots[i];
        require(a!=b && b!=c && a!=c, "three distinct routed hubs");
    }

    std::map<std::pair<int32_t,int32_t>, std::vector<uint32_t>> incidence;
    for (uint32_t event = 0; event < targets.size(); ++event) {
        const auto target = targets[event], query = queries[event];
        require(target >= 0 && size_t(target) < nbase && query >= 0 && size_t(query) < route_slots.size(),
                "event identity");
        for (auto slot : route_slots[query]) incidence[{slot,target}].push_back(event);
    }

    Rows rows(labels.size());
    json selections = json::array();
    uint64_t prefix_covered = 0;
    const std::string objective = c.at("objective");
    if (objective == "frequency") {
        std::vector<std::vector<std::pair<int32_t,int32_t>>> ranking(labels.size());
        for (const auto& [key, events] : incidence)
            ranking[key.first].emplace_back(-int32_t(events.size()), key.second);
        for (size_t slot = 0; slot < ranking.size(); ++slot) {
            auto& rank = ranking[slot];
            std::sort(rank.begin(), rank.end());
            for (size_t j = 0; j < std::min(rank.size(), size_t(cap)); ++j)
                rows[slot].push_back(rank[j].second);
        }
    } else {
        require(objective == "greedy", "known objective");
        if (c.contains("prefix")) {
            Posting prefix(c.at("prefix"), nbase);
            require(prefix.b == 32 && prefix.labels == labels && cap == 64, "original ordered B32");
            for (size_t slot = 0; slot < labels.size(); ++slot) {
                auto first = prefix.targets.begin()+slot*32;
                rows[slot].assign(first, first+prefix.counts[slot]);
            }
        }
        std::vector<uint8_t> covered(targets.size());
        std::vector<Edge> edges;
        edges.reserve(incidence.size());
        for (auto& [key, events] : incidence) {
            const auto [slot,id] = key;
            const auto& row = rows[slot];
            const bool selected = std::find(row.begin(), row.end(), id) != row.end();
            if (selected) for (const auto event : events) covered[event] = 1;
            edges.push_back({slot,id,std::move(events),selected});
        }
        incidence.clear();
        prefix_covered = std::accumulate(covered.begin(), covered.end(), uint64_t(0));
        selections = extend(edges, covered, rows, cap);
    }

    std::vector<int32_t> payload(labels.size()*cap, -1);
    std::vector<uint8_t> counts(labels.size());
    for (size_t row = 0; row < rows.size(); ++row) {
        counts[row] = rows[row].size();
        std::copy(rows[row].begin(), rows[row].end(), payload.begin()+row*cap);
    }
    const std::string prefix = "B"+std::to_string(cap);
    write_raw(out/(prefix+".ids.i32"), payload);
    write_raw(out/(prefix+".counts.i8"), counts);
    const double wall = seconds(start);
    uint64_t coverage = 0;
    for (size_t event = 0; event < targets.size(); ++event) {
        bool seen = false;
        for (const int slot : route_slots[queries[event]]) {
            const auto& row = rows[slot];
            seen |= std::find(row.begin(), row.end(), targets[event]) != row.end();
        }
        coverage += seen;
    }
    if (objective == "greedy") {
        uint64_t gains = prefix_covered;
        for (const auto& step : selections) gains += step.at("gain").get<uint64_t>();
        require(gains == coverage, "accumulated marginal gains reproduce union coverage");
        fresh_json(out/"selections.json", selections);
    }
    const auto filled = std::accumulate(rows.begin(), rows.end(), size_t(0),
        [](size_t count, const auto& row) {return count+row.size();});
    fresh_json(out/"complete.json", {{"method",c.at("method")}, {"seconds",wall}, {"capacity",cap},
        {"prefix_covered",prefix_covered}, {"fit_events",targets.size()}, {"fit_covered",coverage},
        {"postings",filled}, {"hubs",labels.size()}, {"table_payload_bytes",labels.size()*(4*cap+1)},
        {"table_serialized_bytes",labels.size()*(4*cap+1)}});
}

