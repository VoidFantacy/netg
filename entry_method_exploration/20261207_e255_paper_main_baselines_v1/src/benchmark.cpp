// Preserve the E254 search and completion paths in the new timing harness.
#include "e254_frozen.inc"
#include <faiss/IndexHNSW.h>
#include <faiss/index_io.h>

namespace {
using namespace e183;

constexpr std::array<const char*, 6> methods{"NSG", "GATE", "GT10", "B32", "Mixed64", "HNSW"};

std::vector<float> select_queries(const json& c) {
    const Matrix queries(c.at("queries"));
    const auto rows = read_raw<int32_t>(c.at("rows").get<std::string>());
    require(rows.size() == c.at("eval_n") && rows.size() >= 256 &&
            std::is_sorted(rows.begin(), rows.end()) &&
            std::adjacent_find(rows.begin(), rows.end()) == rows.end(), "frozen physical query rows");
    std::vector<float> q(rows.size() * queries.d);
    for (size_t i = 0; i < rows.size(); ++i) {
        require(rows[i] >= 0 && size_t(rows[i]) < queries.n, "query row domain");
        const float* row = queries.row(rows[i]);
        require(std::all_of(row, row+queries.d, [](float x) {return std::isfinite(x);}), "finite query");
        std::copy_n(row, queries.d, q.data()+i*queries.d);
    }
    return q;
}

size_t resident() {
    std::ifstream file("/proc/self/smaps_rollup");
    std::string name;
    while (std::getline(file, name)) {
        if (name.rfind("Rss:", 0) == 0) return std::stoull(name.substr(4))*1024;
    }
    throw std::runtime_error("process RSS measurement failed");
}

template<class T>
size_t vector_bytes(const std::vector<T>& values) {
    return values.capacity()*sizeof(T);
}

size_t router_bytes(const Router& router) {
    // hnswlib graph allocation from the loaded header and per-level block sizes.
    const auto& graph = *router.graph;
    size_t bytes = sizeof(graph) + graph.max_elements_ *
        (graph.size_data_per_element_ + sizeof(char*) + sizeof(int) + sizeof(std::mutex));
    bytes += graph.label_op_locks_.capacity()*sizeof(std::mutex);
    bytes += graph.max_elements_*sizeof(hnswlib::vl_type);
    for (size_t i = 0; i < router.ids.size(); ++i)
        if (graph.element_levels_[i] > 0)
            bytes += graph.size_links_per_element_*graph.element_levels_[i];
    return bytes;
}

void search_hnsw(faiss::IndexHNSWFlat& index, const std::vector<float>& queries,
                 int ef, Batch& packet) {
    std::vector<faiss::idx_t> labels(packet.ids.size());
    index.hnsw.efSearch = ef;
    index.search(packet.n, queries.data(), packet.k, packet.distances.data(), labels.data());
    const bool ip = index.metric_type == faiss::METRIC_INNER_PRODUCT;
    for (size_t i = 0; i < labels.size(); ++i) {
        packet.ids[i] = labels[i];
        if (ip) packet.distances[i] = -packet.distances[i];
    }
}

void validate_hnsw(const Batch& packet, size_t nbase) {
    // Faiss can pad a short result with -1. Keep these positions as misses.
    for (size_t i = 0; i < packet.n; ++i) {
        std::set<int32_t> seen;
        bool padded = false;
        float last_distance = -std::numeric_limits<float>::infinity();
        for (size_t j = i*packet.k; j < (i+1)*packet.k; ++j) {
            const int32_t id = packet.ids[j];
            if (id == -1) {
                padded = true;
                continue;
            }
            const float distance = packet.distances[j];
            require(!padded && id >= 0 && size_t(id) < nbase && seen.insert(id).second &&
                    std::isfinite(distance) && distance >= last_distance, "valid HNSW result");
            last_distance = distance;
        }
    }
}

void benchmark(const json& c) {
    check_threads(c);
    const fs::path root = c.at("output_dir");
    fs::create_directories(root);
    const bool ip = c.at("metric_id") == 0;
    const auto initial_rss = resident();
    json binding;
    auto index = load_index(c, binding);
    index->acsg.set_flat_ip_batch4_enabled(ip);
    const auto nsg_rss = resident();
    const auto* flat = dynamic_cast<const faiss::IndexFlat*>(index->storage);
    const size_t nsg_base = vector_bytes(flat->codes);
    const size_t nsg_graph = size_t(index->ntotal)*index->acsg.final_graph->K*sizeof(int32_t);
    auto gate = std::make_unique<Router>(c.at("gate_router"), index->d, index->ntotal);
    require(gate->gate && gate->ids.size() == 512, "E213/E97 GATE router");
    const auto gate_rss = resident();
    std::unique_ptr<Router> router;
    std::unique_ptr<e254::Pools> pools;
    if (ip) {
        router = std::make_unique<Router>(c.at("router"), index->d, index->ntotal);
        pools = std::make_unique<e254::Pools>(c, index->ntotal);
    }
    const auto hnsw_before = resident();
    std::unique_ptr<faiss::Index> storage;
    faiss::IndexHNSWFlat* hnsw = nullptr;
    size_t hnsw_base = 0, hnsw_graph = 0;
    {
        const std::string path = c.at("hnsw");
        storage.reset(faiss::read_index(path.c_str()));
        hnsw = dynamic_cast<faiss::IndexHNSWFlat*>(storage.get());
        require(hnsw && hnsw->metric_type == index->metric_type && hnsw->d == index->d &&
                hnsw->ntotal == index->ntotal && hnsw->hnsw.nb_neighbors(1) == 32 &&
                hnsw->hnsw.efConstruction == 200, "bound IndexHNSWFlat shape and build settings");
        auto* hflat = dynamic_cast<const faiss::IndexFlat*>(hnsw->storage);
        require(hflat && hflat->codes.size() == flat->codes.size() &&
                hflat->metric_type == flat->metric_type &&
                !std::memcmp(hflat->get_xb(), flat->get_xb(), flat->codes.size()), "same full raw base");
        hnsw_base = vector_bytes(hflat->codes);
        hnsw_graph = vector_bytes(hnsw->hnsw.neighbors) + vector_bytes(hnsw->hnsw.offsets) +
            vector_bytes(hnsw->hnsw.levels) + vector_bytes(hnsw->hnsw.assign_probas) +
            vector_bytes(hnsw->hnsw.cum_nneighbor_per_level);
    }
    const auto hnsw_after = resident();
    const auto queries = select_queries(c);
    const size_t n = queries.size()/index->d;
    require(c.at("queries").at("d") == index->d, "query/graph dimension");

    // Read unrelated plugin sizes on L2 from the same frozen payloads without activating them.
    if (!router) router = std::make_unique<Router>(c.at("router"), index->d, index->ntotal);
    const json memory{
        {"nsg_base_bytes", nsg_base}, {"nsg_graph_bytes", nsg_graph},
        {"nsg_load_rss_bytes", nsg_rss - initial_rss},
        {"gate_load_rss_bytes", gate_rss - nsg_rss},
        {"gate_micro_hnsw_bytes", router_bytes(*gate)},
        {"gate_profile_bytes", vector_bytes(gate->W) + vector_bytes(gate->ids) + vector_bytes(gate->qnorm)},
        {"gt10_micro_hnsw_bytes", router_bytes(*router)},
        {"gt10_profile_bytes", vector_bytes(router->W) + vector_bytes(router->ids) + vector_bytes(router->qnorm)},
        {"hnsw_base_bytes", hnsw_base}, {"hnsw_graph_bytes", hnsw_graph},
        {"hnsw_load_rss_bytes", hnsw_after - hnsw_before},
    };
    const std::array<Method, 2> baseline{{
        {"NSG", "NSG", "", "", nullptr, nullptr},
        {"GATE", "GATE", gate->name, "", gate.get(), nullptr},
    }};
    auto execute = [&](int arm, int param, Batch& packet) {
        if (arm < 2) run_batch(*index, queries, param, baseline[arm], packet);
        else if (arm < 5)
            e254::search(*pools, *index, *router, queries, packet, param, static_cast<e254::Mode>(arm-2));
        else search_hnsw(*hnsw, queries, param, packet);
    };

    int ordinal = 0, measured = 0;
    for (const int k : {1,100}) {
        std::map<int, std::vector<int>> schedule;
        const std::vector<int> arms = ip ? std::vector<int>{0,1,2,3,4} : std::vector<int>{0,1};
        for (const int l : c.at("grids").at(std::to_string(k)).get<std::vector<int>>())
            schedule[l] = arms;
        for (const int ef : c.at("ef_grids").at(std::to_string(k)).get<std::vector<int>>())
            schedule[ef].push_back(5);
        for (const auto& [param, group] : schedule) {
            require(param >= k, "real K parameter floor");
            const auto point = root / ("K"+std::to_string(k)+"_P"+std::to_string(param));
            measured += group.size();
            const int first_arm = ordinal++ % group.size();
            if (fs::exists(point/"complete.json")) continue;
            fs::path stage = point.string()+".work";
            for (int attempt=2; fs::exists(stage); ++attempt)
                stage = point.string()+".work"+std::to_string(attempt);
            fresh_dir(stage);
            Batch warm(256,k), destination(n,k);
            std::array<std::unique_ptr<Batch>, methods.size()> first;
            int order = 0;
            for (int rep=0; rep<2; ++rep) {
                for (size_t offset=0; offset<group.size(); ++offset) {
                    const auto arm = group[(first_arm+(rep ? group.size()-1-offset : offset)) % group.size()];
                    check_threads(c);
                    execute(arm, param, warm);
                    const auto start = Clock::now();
                    {
                        Batch source(n,k);
                        execute(arm, param, source);
                        copy_packet(source, destination);
                        asm volatile("" :: "g"(destination.ids.data()), "g"(source.ids.data()) : "memory");
                    }
                    const double wall = seconds(start);
                    check_threads(c);
                    if (arm == 5) validate_hnsw(destination, index->ntotal);
                    else validate(destination, index->ntotal);
                    const auto dir = stage / methods[arm];
                    if (!rep) {
                        first[arm] = std::make_unique<Batch>(destination);
                        destination.save(dir/"raw", false);
                    } else {
                        all_same(destination, *first[arm]);
                    }
                    const json log{{"method",methods[arm]}, {"K",k}, {"param",param}, {"n",n},
                        {"rep",rep}, {"seconds",wall}, {"qps",n/wall}, {"order",++order},
                        {"cpu",sched_getcpu()}, {"threads",process_threads()}, {"sha256",packet_sha(destination)}};
                    fresh_json(dir/("round"+std::to_string(rep)+".json"), log);
                    std::cout << log.dump() << std::endl;
                }
            }
            fresh_json(stage/"complete.json", {{"points",group.size()}, {"batches",group.size()*2}});
            fs::rename(stage, point);
        }
    }
    fresh_json(root/"complete.json", {{"status","PASS_E255_FORMAL"}, {"points",measured},
        {"batches",measured*2}, {"public_GT_read",false}, {"binding",binding}, {"memory",memory},
        {"hnsw",true}, {"backend",ip?"SPAN4":"scalar"}});
}
}

int main(int argc, char** argv) {
    try {
        require(argc == 2, "benchmark config.json");
        const auto c = read_json(argv[1]);
        require(!c.contains("test_gt") && !c.contains("train_gt"), "GT excluded from timing");
        benchmark(c);
        return 0;
    } catch (const std::exception& error) {
        std::cerr << "E255: " << error.what() << std::endl;
        return 1;
    }
}
