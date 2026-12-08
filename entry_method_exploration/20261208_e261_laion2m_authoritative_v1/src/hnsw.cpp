#include "../../20261207_e255_paper_main_baselines_v1/src/e254_frozen.inc"

#include <faiss/IndexHNSW.h>
#include <faiss/impl/ResultHandler.h>
#include <faiss/index_io.h>
#include <faiss/utils/distances.h>
#include <unordered_set>

namespace {
using namespace e183;
using Handler = faiss::HeapBlockResultHandler<faiss::HNSW::C>;

constexpr std::array<const char*, 3> arms{
    "HNSW", "HNSW+GT10", "HNSW+GT10+Greedy64"
};
constexpr std::array<int, 3> teacher_ef{176, 192, 208};

template <class T>
size_t bytes(const std::vector<T>& v) {
    return sizeof(T) * v.capacity();
}

bool supported_index(const faiss::IndexHNSWFlat* index, const json& c) {
    return index && index->metric_type == faiss::METRIC_INNER_PRODUCT &&
        index->d == c.at("d") && index->ntotal == c.at("base_n") &&
        index->hnsw.nb_neighbors(1) == 32 && index->hnsw.efConstruction == 200 &&
        index->hnsw.search_bounded_queue;
}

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

struct Context {
    std::unique_ptr<const faiss::Index> owner;
    const faiss::IndexHNSWFlat* index;
    Router router;
    std::array<std::unique_ptr<Bank>, 1> banks;

    explicit Context(const json& c)
        : owner(faiss::read_index(c.at("hnsw").get<std::string>().c_str())),
          index(dynamic_cast<const faiss::IndexHNSWFlat*>(owner.get())),
          router(c.at("router"), c.at("d"), c.at("base_n")) {
        require(supported_index(index, c), "E255 IP IndexHNSWFlat, M32 efConstruction200");
        require(router.ids.size() == 815 && !router.gate, "frozen GT10 router");
        if (c.contains("banks")) {
            const auto labels = read_raw<int32_t>(c.at("hubs").get<std::string>());
            auto ordered = router.ids;
            std::sort(ordered.begin(), ordered.end());
            auto table_labels = labels;
            std::sort(table_labels.begin(), table_labels.end());
            require(ordered == table_labels, "posting rows match frozen route labels");
            for (size_t i = 0; i < banks.size(); ++i)
                banks[i] = std::make_unique<Bank>(fs::path(c.at("banks").at(i)), labels,
                                                 64, index->ntotal);
        }
    }

    json memory() const {
        const auto* flat = dynamic_cast<const faiss::IndexFlat*>(index->storage);
        require(flat, "Flat storage for memory accounting");
        const auto& h = index->hnsw;
        const auto& r = *router.graph;
        size_t micro = sizeof(r) + r.max_elements_ *
            (r.size_data_per_element_ + sizeof(char*) + sizeof(int) + sizeof(std::mutex));
        micro += bytes(r.label_op_locks_) + r.max_elements_ * sizeof(hnswlib::vl_type);
        for (size_t i = 0; i < router.ids.size(); ++i)
            if (r.element_levels_[i] > 0)
                micro += r.size_links_per_element_ * r.element_levels_[i];
        json tables = json::array();
        for (const auto& bank : banks) {
            if (!bank) continue;
            tables.push_back({{"posting_bytes", bytes(bank->targets) + bytes(bank->counts)},
                              {"lookup_bytes", bytes(bank->keys) + bytes(bank->slots)}});
        }
        return {{"base_bytes", bytes(flat->codes)},
                {"graph_bytes", bytes(h.neighbors) + bytes(h.offsets) + bytes(h.levels) +
                    bytes(h.assign_probas) + bytes(h.cum_nneighbor_per_level)},
                {"router_profile_bytes", bytes(router.W) + bytes(router.ids) + bytes(router.qnorm)},
                {"router_micro_hnsw_bytes", micro}, {"tables", tables}};
    }
};

void complete(const Bank& bank, const int32_t* seeds, int nseed, faiss::DistanceComputer& dc,
              faiss::idx_t* ids, float* distances, int k) {
    using Record = Posting::Record;
    e216::IdSet<512> seen;
    std::array<Record, 100> heap;
    int size = 0;
    for (int j = 0; j < k && ids[j] >= 0; ++j) {
        seen.add(ids[j]);
        heap[size++] = {ids[j], distances[j], uint32_t(j), false};
    }
    std::array<int32_t, 192> candidates;
    int count = 0;
    for (int j = 0; j < nseed; ++j) {
        const int slot = bank.lookup(seeds[j]);
        if (slot < 0) throw std::runtime_error("route has no residual row");
        const auto* row = bank.targets.data() + size_t(slot)*bank.b;
        for (int p = 0; p < bank.counts[slot]; ++p) {
            const int id = row[p];
            if (seen.has(id)) continue;
            seen.add(id);
            candidates[count++] = id;
        }
    }
    if (!count) return;
    std::make_heap(heap.begin(), heap.begin()+size, Posting::better);
    auto add = [&](int pos, float value) {
        if (!std::isfinite(value)) throw std::runtime_error("non-finite raw-IP score");
        const Record record{candidates[pos], value, uint32_t(k+pos), false};
        if (size < k) {
            heap[size++] = record;
        } else {
            if (value >= heap.front().distance) return;
            std::pop_heap(heap.begin(), heap.begin()+size, Posting::better);
            heap[size-1] = record;
        }
        std::push_heap(heap.begin(), heap.begin()+size, Posting::better);
    };
    int p = 0;
    for (; p+3 < count; p += 4) {
        const auto* id = candidates.data()+p;
        float scores[4];
        dc.distances_batch_4(id[0], id[1], id[2], id[3], scores[0], scores[1], scores[2], scores[3]);
        for (int j = 0; j < 4; ++j) add(p+j, scores[j]);
    }
    for (; p < count; ++p) add(p, dc(candidates[p]));
    std::sort_heap(heap.begin(), heap.begin()+size, Posting::better);
    for (int j = 0; j < size; ++j) {
        ids[j] = heap[j].id;
        distances[j] = heap[j].distance;
    }
}

void search(Context& ctx, int arm, const std::vector<float>& queries, int ef, Batch& packet) {
    const auto& index = *ctx.index;
    faiss::SearchParametersHNSW params;
    params.efSearch = ef;
    params.check_relative_distance = index.hnsw.check_relative_distance;
    params.bounded_queue = index.hnsw.search_bounded_queue;
    std::vector<faiss::idx_t> labels(packet.ids.size());
    if (arm == 0) {
        index.search(packet.n, queries.data(), packet.k, packet.distances.data(), labels.data(), &params);
        for (auto& distance : packet.distances) distance = -distance;
    } else {
        const Bank* bank = arm >= 2 ? ctx.banks[arm-2].get() : nullptr;
        faiss::NegativeDistanceComputer dc(index.storage->get_distance_computer());
        faiss::VisitedTable visited(index.ntotal);
        faiss::HNSWStats stats;
        Handler handler(packet.n, packet.distances.data(), labels.data(), packet.k);
        Handler::SingleResultHandler result(handler);
        for (size_t row = 0; row < packet.n; ++row) {
            const float* query = queries.data() + row*index.d;
            const auto route = ctx.router.route(query);
            std::array<int32_t, 3> seeds;
            std::array<float, 3> seed_distances;
            int nseed = 0;
            dc.set_query(query);
            for (size_t j = 0; j < seeds.size(); ++j) {
                const int32_t id = route.ids[j];
                if (id < 0 || id >= index.ntotal) throw std::runtime_error("seed ID outside HNSW base");
                if (std::find(seeds.begin(), seeds.begin()+nseed, id) != seeds.begin()+nseed) continue;
                seeds[nseed] = id;
                seed_distances[nseed++] = dc(id);
                packet.entries[row*3+j] = id;
                packet.profile_distances[row*3+j] = route.distances[j];
            }
            result.begin(row);
            // Faiss type 2 inserts all seeds into one MinimaxHeap and marks
            // them visited inside the native layer-0 search_from_candidates.
            index.hnsw.search_level_0(dc, result, nseed, seeds.data(), seed_distances.data(),
                                     2, stats, visited, &params);
            result.end();
            if (bank) complete(*bank, seeds.data(), nseed, dc, labels.data()+row*packet.k,
                               packet.distances.data()+row*packet.k, packet.k);
            visited.advance();
        }
    }
    std::copy(labels.begin(), labels.end(), packet.ids.begin());
}

void validate_main(const Batch& packet, size_t nbase) {
    for (size_t row = 0; row < packet.n; ++row) {
        std::set<int32_t> seen;
        bool padded = false;
        float last = -std::numeric_limits<float>::infinity();
        for (size_t j = row*packet.k; j < (row+1)*packet.k; ++j) {
            const int id = packet.ids[j];
            if (id == -1) {
                padded = true;
                continue;
            }
            const float distance = packet.distances[j];
            require(!padded && id >= 0 && size_t(id) < nbase && seen.insert(id).second &&
                    std::isfinite(distance) && distance >= last, "valid native HNSW top K");
            last = distance;
        }
    }
}

void collect_teacher(const json& c) {
    check_threads(c);
    const auto started = Clock::now();
    Context ctx(c);
    const Matrix train(c.at("queries"));
    require(train.d == ctx.index->d, "teacher query dimension");
    const auto queries = train.copy();
    const fs::path root = c.at("output_dir");
    fresh_dir(root);
    json results = json::array();
    for (const auto ef : teacher_ef) {
        check_threads(c);
        const auto start = Clock::now();
        Batch packet(train.n, 100);
        search(ctx, 1, queries, ef, packet);
        const double wall = seconds(start);
        check_threads(c);
        validate_main(packet, ctx.index->ntotal);
        const auto dir = root/("K100_L"+std::to_string(ef));
        packet.save(dir/"raw", false);
        results.push_back({{"efSearch", ef}, {"K", 100}, {"n", train.n},
                           {"search_seconds", wall}, {"cpu", sched_getcpu()},
                           {"threads", process_threads()}, {"sha256", packet_sha(packet)}});
        std::cout << results.back().dump() << std::endl;
    }
    fresh_json(root/"complete.json", {{"results", results}, {"elapsed_seconds", seconds(started)},
                                      {"public_GT_read", false}});
}

void benchmark(const json& c) {
    check_threads(c);
    Context ctx(c);
    const auto queries = e254::select_queries(c);
    const size_t n = c.at("eval_n");
    require(queries.size() == n*ctx.index->d, "frozen test query dimension");
    const fs::path root = c.at("output_dir");
    fs::create_directories(root);
    int ordinal = 0;
    for (const int k : {1, 100}) {
        for (const int ef : c.at("ef_grids").at(std::to_string(k)).get<std::vector<int>>()) {
            require(ef >= k, "real K efSearch floor");
            const int first_arm = ordinal++ % arms.size();
            const auto point = root/("K"+std::to_string(k)+"_P"+std::to_string(ef));
            if (fs::exists(point/"complete.json")) continue;
            fs::path stage = point.string()+".work";
            for (int attempt = 2; fs::exists(stage); ++attempt)
                stage = point.string()+".work"+std::to_string(attempt);
            fresh_dir(stage);
            Batch warm(256, k), destination(n, k);
            std::array<std::unique_ptr<Batch>, arms.size()> first;
            int order = 0;
            for (int rep = 0; rep < 2; ++rep) {
                for (size_t offset = 0; offset < arms.size(); ++offset) {
                    const auto arm = (first_arm+(rep ? arms.size()-1-offset : offset)) % arms.size();
                    check_threads(c);
                    search(ctx, arm, queries, ef, warm);
                    const auto start = Clock::now();
                    {
                        Batch source(n, k);
                        search(ctx, arm, queries, ef, source);
                        copy_packet(source, destination);
                        asm volatile("" :: "g"(destination.ids.data()), "g"(source.ids.data()) : "memory");
                    }
                    const double wall = seconds(start);
                    check_threads(c);
                    validate_main(destination, ctx.index->ntotal);
                    const auto dir = stage/arms[arm];
                    if (rep == 0) {
                        first[arm] = std::make_unique<Batch>(destination);
                        destination.save(dir/"raw", false);
                    } else {
                        all_same(destination, *first[arm]);
                    }
                    const json log{{"method", arms[arm]}, {"K", k}, {"param", ef}, {"n", n},
                        {"rep", rep}, {"seconds", wall}, {"qps", n/wall}, {"order", ++order},
                        {"cpu", sched_getcpu()}, {"threads", process_threads()},
                        {"sha256", packet_sha(destination)}};
                    fresh_json(dir/("round"+std::to_string(rep)+".json"), log);
                    std::cout << log.dump() << std::endl;
                }
            }
            fresh_json(stage/"complete.json", {{"points", arms.size()}, {"batches", 2*arms.size()}});
            fs::rename(stage, point);
        }
    }
    fresh_json(root/"complete.json", {{"status", "PASS_E261_HNSW"}, {"points", ordinal*arms.size()},
        {"batches", ordinal*2*arms.size()}, {"public_GT_read", false}, {"memory", ctx.memory()}});
}

}

int main(int argc, char** argv) {
    try {
        e183::require(argc == 3, "benchmark teacher|formal config.json");
        const auto c = e183::read_json(argv[2]);
        e183::require(!c.contains("test_gt") && !c.contains("train_gt"), "GT excluded from search");
        const std::string mode = argv[1];
        if (mode == "teacher") collect_teacher(c);
        else if (mode == "formal") benchmark(c);
        else throw std::runtime_error("unknown mode");
        return 0;
    } catch (const std::exception& error) {
        std::cerr << "E259: " << error.what() << std::endl;
        return 1;
    }
}
