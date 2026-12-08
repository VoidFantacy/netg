#include "../../20261207_e255_paper_main_baselines_v1/src/e254_frozen.inc"

namespace e257 {
using namespace e183;
using e254::Ledger;
using e254::Pools;
using e216::IdSet;

constexpr std::array<const char*, 9> methods{
    "NSG", "GATE", "GATE+Greedy32", "GATE+Greedy64", "GT10",
    "Freq64", "Greedy64", "SingleL176-64", "Mixed64"
};

// Contiguous posting rows indexed by actual routed base IDs.
struct Bank {
    int b;
    std::vector<int32_t> targets, keys, slots;
    std::vector<uint8_t> counts;

    Bank(const fs::path& path, const std::vector<int32_t>& hubs, int cap, size_t nbase)
        : b(cap),
          targets(read_raw<int32_t>(path/("B"+std::to_string(b)+".ids.i32"))),
          counts(read_raw<uint8_t>(path/("B"+std::to_string(b)+".counts.i8"))) {
        require(targets.size() == hubs.size()*b && counts.size() == hubs.size(), "posting shape");
        size_t size = 1;
        while (size < 2*hubs.size()) size *= 2;
        keys.assign(size, -1);
        slots.assign(size, -1);
        for (size_t row = 0; row < hubs.size(); ++row) {
            require(hubs[row] >= 0 && size_t(hubs[row]) < nbase && counts[row] <= b, "posting domain");
            const auto slot = locate(hubs[row]);
            require(keys[slot] == -1, "distinct posting hubs");
            keys[slot] = hubs[row];
            slots[slot] = row;
            std::set<int32_t> seen;
            for (int j = 0; j < b; ++j) {
                const auto id = targets[row*b+j];
                require(j < counts[row] ? id >= 0 && size_t(id) < nbase && seen.insert(id).second
                                        : id == -1, "valid posting entries");
            }
        }
    }

    size_t locate(int32_t hub) const {
        const auto mask = keys.size()-1;
        size_t slot = (uint32_t(hub)*2654435761u) & mask;
        while (keys[slot] != -1 && keys[slot] != hub) slot = (slot+1) & mask;
        return slot;
    }

    int lookup(int32_t hub) const { return slots[locate(hub)]; }
};

void routed(acsg::IndexACSGFlat& idx, Router& router, const std::vector<float>& queries,
            Batch& packet, int l, Pools* scorer, const Bank* bank) {
    const int k = packet.k, d = idx.d;
    idx.acsg.search_L = l;
    std::vector<std::vector<acsg::EnterPoint>> entries(packet.n);
    for (size_t i = 0; i < packet.n; ++i) {
        const auto route = router.route(queries.data() + i*d);
        for (int j = 0; j < 3; ++j) {
            packet.entries[3*i+j] = route.ids[j];
            packet.profile_distances[3*i+j] = route.distances[j];
            entries[i].emplace_back(route.ids[j], 1.f);
        }
    }

    faiss::VisitedTable visited(idx.ntotal);
    std::unique_ptr<faiss::DistanceComputer> dc(acsg::storage_distance_computer(idx.storage));
    std::vector<acsg::Neighbor> scratch;
    std::array<faiss::idx_t, 100> ids;
    for (size_t i = 0; i < packet.n; ++i) {
        dc->set_query(queries.data() + i*d);
        visited.advance();
        auto* distances = packet.distances.data() + i*k;
        idx.acsg.search_new(*dc, k, ids.data(), distances, visited, 2, entries[i], &scratch);
        if (bank) {
            Ledger plan;
            IdSet<512> seen;
            for (int pos = 0; pos < k; ++pos) seen.add(ids[pos]);
            for (const auto hub : e254::route_at(packet, i)) {
                const int slot = bank->lookup(hub);
                if (slot < 0) throw std::runtime_error("missing posting row");
                const auto* row = bank->targets.data() + size_t(slot)*bank->b;
                for (int pos = 0; pos < bank->counts[slot]; ++pos) {
                    const auto id = row[pos];
                    if (seen.has(id)) continue;
                    seen.add(id);
                    plan.ids[plan.exact++] = id;
                }
            }
            scorer->score(plan, *dc, ids.data(), distances, k, false);
        }
        std::copy_n(ids.begin(), k, packet.ids.begin() + i*k);
    }
}

void teacher_run(const json& c) {
    check_threads(c);
    const auto start = Clock::now();
    const fs::path root = c.at("output_dir");
    fresh_dir(root);
    json binding;
    auto idx = load_index(c, binding);
    idx->acsg.set_flat_ip_batch4_enabled(true);
    Router gate(c.at("gate_router"), idx->d, idx->ntotal);
    require(gate.gate && gate.ids.size() == 512, "frozen GATE");
    const Matrix train(c.at("queries"));
    const auto queries = train.copy();
    json results = json::array();
    for (int l : {176, 192, 208}) {
        check_threads(c);
        Batch packet(train.n, 100);
        const auto t = Clock::now();
        routed(*idx, gate, queries, packet, l, nullptr, nullptr);
        const auto wall = seconds(t);
        check_threads(c);
        validate(packet, idx->ntotal);
        packet.save(root/("K100_L" + std::to_string(l))/"raw", false);
        results.push_back({{"L",l}, {"K",100}, {"n",train.n}, {"search_seconds",wall},
                           {"cpu",sched_getcpu()}, {"threads",process_threads()},
                           {"sha256",packet_sha(packet)}});
        std::cout << results.back().dump() << std::endl;
    }
    fresh_json(root/"complete.json", {{"binding",binding}, {"results",results},
        {"elapsed_seconds",seconds(start)}, {"public_GT_read",false}});
}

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
    require(targets.size() == queries.size() && routes.size()%3 == 0 && (cap==32 || cap==64),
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

void benchmark(const json& c) {
    check_threads(c);
    const fs::path root = c.at("output_dir");
    fs::create_directories(root);
    json binding;
    auto idx = load_index(c, binding);
    idx->acsg.set_flat_ip_batch4_enabled(true);
    Router gt10(c.at("router"), idx->d, idx->ntotal), gate(c.at("gate_router"), idx->d, idx->ntotal);
    require(gate.gate && gate.ids.size() == 512 && !gt10.gate, "frozen GT10 and GATE");
    Pools scorer(c, idx->ntotal);
    const Posting original(c.at("table"), idx->ntotal);
    require(original.H == gt10.ids.size() &&
            std::set<int32_t>(original.labels.begin(), original.labels.end()) ==
            std::set<int32_t>(gt10.ids.begin(), gt10.ids.end()), "matching GT10 and posting hubs");
    std::array<std::unique_ptr<Bank>, methods.size()> banks;
    for (size_t arm = 0; arm < methods.size(); ++arm) {
        if (!c.at("banks").contains(methods[arm])) continue;
        banks[arm] = std::make_unique<Bank>(fs::path(c.at("banks").at(methods[arm])),
                                           arm < 4 ? gate.ids : original.labels,
                                           arm == 2 ? 32 : 64, idx->ntotal);
    }
    const auto queries = e254::select_queries(c);
    const size_t n = queries.size()/idx->d;
    require(n == 3072, "formal public holdout shape");
    const Method nsg{"NSG", "NSG", "", "", nullptr, nullptr};
    const auto execute = [&](size_t arm, int l, Batch& packet) {
        if (arm == 0) run_batch(*idx, queries, l, nsg, packet);
        else routed(*idx, arm < 4 ? gate : gt10, queries, packet, l, &scorer, banks[arm].get());
    };

    int ordinal = 0;
    constexpr auto size = methods.size();
    for (const int k : {1, 100}) {
        for (const int l : c.at("grids").at(std::to_string(k)).get<std::vector<int>>()) {
            require(l >= k, "real K parameter floor");
            const auto point = root/("K"+std::to_string(k)+"_P"+std::to_string(l));
            const auto first_arm = ordinal++ % size;
            if (fs::exists(point/"complete.json")) continue;
            fs::path stage = point.string()+".work";
            for (int attempt = 2; fs::exists(stage); ++attempt)
                stage = point.string()+".work"+std::to_string(attempt);
            fresh_dir(stage);
            Batch warm(256,k), destination(n,k);
            std::array<std::unique_ptr<Batch>, size> first;
            int order = 0;
            for (int rep = 0; rep < 2; ++rep) {
                for (size_t offset = 0; offset < size; ++offset) {
                    const auto arm = (first_arm + (rep ? size-1-offset : offset)) % size;
                    check_threads(c);
                    execute(arm, l, warm);
                    const auto start = Clock::now();
                    {
                        Batch source(n,k);
                        execute(arm, l, source);
                        copy_packet(source, destination);
                        asm volatile("" :: "g"(destination.ids.data()), "g"(source.ids.data()) : "memory");
                    }
                    const auto wall = seconds(start);
                    check_threads(c);
                    validate(destination, idx->ntotal);
                    const auto dir = stage/methods[arm];
                    if (!rep) {
                        first[arm] = std::make_unique<Batch>(destination);
                        destination.save(dir/"raw", false);
                    } else {
                        all_same(destination, *first[arm]);
                    }
                    const json log{{"method",methods[arm]}, {"K",k}, {"L",l}, {"n",n},
                        {"rep",rep}, {"seconds",wall}, {"qps",n/wall}, {"order",++order},
                        {"cpu",sched_getcpu()}, {"threads",process_threads()}, {"sha256",packet_sha(destination)}};
                    fresh_json(dir/("round"+std::to_string(rep)+".json"), log);
                    std::cout << log.dump() << std::endl;
                }
            }
            fresh_json(stage/"complete.json", {{"points",size}, {"batches",2*size}});
            fs::rename(stage, point);
        }
    }
    rusage usage{};
    require(getrusage(RUSAGE_SELF, &usage) == 0, "peak process RSS");
    fresh_json(root/"complete.json", {{"status","PASS_E257_FORMAL"}, {"points",ordinal*size},
        {"batches",2*ordinal*size}, {"backend","SPAN4"}, {"peak_rss_kib",usage.ru_maxrss},
        {"public_GT_read",false}, {"binding",binding}});
}
}

int main(int argc, char** argv) {
    using namespace e257;
    try {
        require(argc == 3, "benchmark teacher|compile|formal config.json");
        const std::string mode = argv[1];
        const auto c = read_json(argv[2]);
        require(!c.contains("test_gt") && !c.contains("train_gt"), "GT excluded from native runner");
        if (mode == "teacher") teacher_run(c);
        else if (mode == "compile") compile_table(c);
        else if (mode == "formal") benchmark(c);
        else throw std::runtime_error("unknown mode");
        return 0;
    } catch (const std::exception& error) {
        std::cerr << "E257: " << error.what() << std::endl;
        return 1;
    }
}
