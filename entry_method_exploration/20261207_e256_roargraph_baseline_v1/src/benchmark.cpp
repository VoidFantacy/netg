#include "index_bipartite.h"
#include <omp.h>
#include <sched.h>

#include <chrono>
#include <cstdint>
#include <filesystem>
#include <iomanip>
#include <stdexcept>

namespace fs = std::filesystem;
using Clock = std::chrono::steady_clock;

void require(bool ok, const char* message) {
    if (!ok) throw std::runtime_error(message);
}

size_t status_number(const char* file, const std::string& key) {
    std::ifstream in(file);
    for (std::string line; std::getline(in, line);) {
        if (line.rfind(key, 0) == 0) return std::stoull(line.substr(key.size()));
    }
    throw std::runtime_error("missing process status field " + key);
}

void verify_single_thread() {
    cpu_set_t mask;
    CPU_ZERO(&mask);
    require(sched_getaffinity(0, sizeof(mask), &mask) == 0 &&
            CPU_COUNT(&mask) == 1 && CPU_ISSET(15, &mask) && sched_getcpu() == 15,
            "expected CPU15 affinity");
    require(omp_get_max_threads() == 1 && status_number("/proc/self/status", "Threads:") == 1,
            "expected one process thread");
    for (const char* name : {"OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "BLAS_NUM_THREADS",
                             "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"}) {
        const char* value = std::getenv(name);
        require(value && std::string(value) == "1", "expected one library thread");
    }
}

struct Packet {
    size_t n, k;
    std::vector<uint32_t> ids;
    std::vector<float> distances;
    std::vector<int32_t> entries;
    std::vector<float> profile_distances;
    std::vector<uint64_t> route_ndc, graph_ndc;

    Packet(size_t rows, size_t topk, uint32_t entry)
        : n(rows), k(topk), ids(n*k), distances(n*k), entries(n*3, -1), profile_distances(n*3),
          route_ndc(n), graph_ndc(n) {
        for (size_t i = 0; i < n; ++i) entries[i*3] = static_cast<int32_t>(entry);
    }
};

void copy_packet(const Packet& source, Packet& destination) {
    std::copy(source.ids.begin(), source.ids.end(), destination.ids.begin());
    std::copy(source.distances.begin(), source.distances.end(), destination.distances.begin());
    std::copy(source.entries.begin(), source.entries.end(), destination.entries.begin());
    std::copy(source.profile_distances.begin(), source.profile_distances.end(), destination.profile_distances.begin());
    std::copy(source.route_ndc.begin(), source.route_ndc.end(), destination.route_ndc.begin());
    std::copy(source.graph_ndc.begin(), source.graph_ndc.end(), destination.graph_ndc.begin());
}

void search_batch(efanna2e::IndexBipartite& index, const float* queries, uint32_t d,
                  const efanna2e::Parameters& parameters, Packet& output) {
    std::vector<float> scores(output.k);
    for (size_t row = 0; row < output.n; ++row) {
        index.SearchRoarGraph(queries+row*d, output.k, row, parameters,
                              output.ids.data()+row*output.k, scores);
        std::copy(scores.begin(), scores.end(), output.distances.begin()+row*output.k);
    }
}

template<class T>
void save(const fs::path& path, const std::vector<T>& data) {
    std::ofstream out(path, std::ios::binary);
    out.exceptions(std::ios::failbit | std::ios::badbit);
    out.write(reinterpret_cast<const char*>(data.data()), data.size()*sizeof(T));
    out.close();
}

int main(int argc, char** argv) {
    try {
        require(argc >= 5, "benchmark DIRECTORY THREADS mips K:L [K:L ...]");
        require(std::string(argv[2]) == "1" && std::string(argv[3]) == "mips", "expected single-thread raw MIPS");
        omp_set_dynamic(false);
        omp_set_num_threads(1);
        verify_single_thread();
        const fs::path dir = argv[1];
        const auto base_path = dir/"base.fbin";
        const auto eval_path = dir/"eval.fbin";
        const auto graph_path = dir/"roar.index";
        uint32_t nbase, d, nq, qd, entry, graph_rows;
        efanna2e::load_meta<float>(base_path.c_str(), nbase, d);
        efanna2e::load_meta<float>(eval_path.c_str(), nq, qd);
        require(nq == 3072 && qd == d && d % 8 == 0, "E255 raw query shape");
        std::ifstream graph_header(graph_path, std::ios::binary);
        graph_header.read(reinterpret_cast<char*>(&entry), sizeof(entry));
        graph_header.read(reinterpret_cast<char*>(&graph_rows), sizeof(graph_rows));
        require(graph_header.good() && entry < nbase && graph_rows == nbase, "projection graph header");

        float* queries_raw = nullptr;
        efanna2e::load_data<float>(eval_path.c_str(), nq, qd, queries_raw);
        const std::unique_ptr<float, decltype(&std::free)> queries(queries_raw, std::free);
        const auto before_load = status_number("/proc/self/smaps_rollup", "Rss:") * 1024;
        efanna2e::IndexBipartite index(d, nbase, efanna2e::INNER_PRODUCT, nullptr);
        require(!index.need_normalize, "raw MIPS must preserve vectors");
        index.LoadSearchNeededData(base_path.c_str(), "");
        index.LoadProjectionGraph(graph_path.c_str());
        index.InitVisitedListPool(1);
        const auto after_load = status_number("/proc/self/smaps_rollup", "Rss:") * 1024;
        std::cout << "MEMORY\t" << before_load << '\t' << after_load << std::endl;

        efanna2e::Parameters parameters;
        parameters.Set<uint32_t>("num_threads", 1);
        for (int arg = 4; arg < argc; ++arg) {
            const std::string point = argv[arg];
            const auto colon = point.find(':');
            require(colon != std::string::npos, "K:L argument");
            const auto k = std::stoul(point.substr(0, colon));
            const auto l = static_cast<uint32_t>(std::stoul(point.substr(colon + 1)));
            require((k == 1 || k == 100) && l >= k && l <= nbase, "true K and L bound");
            parameters.Set<uint32_t>("L_pq", l);
            const auto out = dir/"raw"/("K"+std::to_string(k)+"_L"+std::to_string(l));
            require(fs::create_directory(out), "new point output");
            Packet warm(256, k, entry), destination(nq, k, entry);

            for (int rep = 1; rep <= 2; ++rep) {
                verify_single_thread();
                search_batch(index, queries.get(), d, parameters, warm);
                const auto start = Clock::now();
                {
                    Packet source(nq, k, entry);
                    search_batch(index, queries.get(), d, parameters, source);
                    copy_packet(source, destination);
                    asm volatile("" :: "g"(destination.ids.data()), "g"(source.ids.data()) : "memory");
                }
                const double seconds = std::chrono::duration<double>(Clock::now()-start).count();
                verify_single_thread();
                const auto resident = status_number("/proc/self/smaps_rollup", "Rss:") * 1024;
                save(out/("ids.r"+std::to_string(rep)+".u32"), destination.ids);
                save(out/("distances.r"+std::to_string(rep)+".f32"), destination.distances);
                std::cout << std::setprecision(17) << "POINT\t" << k << '\t' << l << '\t' << rep << '\t'
                          << seconds << '\t' << nq/seconds << '\t' << sched_getcpu() << "\t1\t"
                          << resident << std::endl;
            }
        }
    } catch (const std::exception& e) {
        std::cerr << e.what() << std::endl;
        return 1;
    }
}
