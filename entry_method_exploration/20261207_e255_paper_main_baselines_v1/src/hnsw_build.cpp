#define main embedded_e206_main
#include "../../20261120_residual_budget_matched_table_v1/src/common.inc"
#undef main
#include <faiss/IndexHNSW.h>
#include <faiss/index_io.h>
#include <sys/resource.h>

using namespace e183;

int main(int argc, char** argv) {
    try {
        require(argc == 2, "hnsw_build build-config.json");
        const auto c = read_json(argv[1]);
        require(c.size() == 4, "build config contains only base, metric, output and threads");
        const fs::path output = c.at("output");
        require(!fs::exists(output) && !fs::exists(output.string()+".partial"), "fresh index destination");
        const int threads = c.at("threads");
        const int metric = c.at("metric_id");
        require(metric == 0 || metric == 1, "IP / L2 metric");
        omp_set_dynamic(0);
        omp_set_num_threads(threads);
        int actual = 0;
#pragma omp parallel
        {
#pragma omp single
            actual = omp_get_num_threads();
        }
        require(actual == threads, "actual offline OpenMP team");
        const auto start = Clock::now();
        const Matrix base(c.at("base"));
        require(base.n == base.total && base.start == 0, "full frozen base");
        std::vector<float> unpacked;
        const float* vectors;
        if (base.format == "fvecs") {
            unpacked.resize(base.n * base.d);
            for (size_t i = 0; i < base.n; ++i)
                std::copy_n(base.row(i), base.d, unpacked.data() + i * base.d);
            vectors = unpacked.data();
        } else {
            vectors = base.row(0);
        }
        const double load_seconds = seconds(start);
        faiss::IndexHNSWFlat index(base.d, 32, static_cast<faiss::MetricType>(metric));
        index.hnsw.efConstruction = 200;
        index.verbose = true;
        std::cout << "BUILD_START " << base.n << " rows, threads=" << actual << std::endl;
        const auto add_start = Clock::now();
        index.add(base.n, vectors);
        const double build_seconds = seconds(add_start);
        require(size_t(index.ntotal) == base.n, "all base rows indexed");
        const auto* flat = dynamic_cast<const faiss::IndexFlat*>(index.storage);
        require(flat && !std::memcmp(flat->get_xb(), vectors, base.n * base.d * 4), "full raw vector identity");
        const auto io_start = Clock::now();
        faiss::write_index(&index, (output.string()+".partial").c_str());
        fs::rename(output.string()+".partial", output);
        const double save_seconds = seconds(io_start);
        struct rusage usage{};
        require(!getrusage(RUSAGE_SELF, &usage), "build peak RSS");
        fresh_json(output.string()+".json", {{"M",32}, {"efConstruction",200},
            {"metric_id",metric}, {"N",base.n}, {"d",base.d}, {"threads",actual},
            {"base_load_seconds",load_seconds}, {"build_seconds",build_seconds},
            {"save_seconds",save_seconds}, {"total_seconds",seconds(start)},
            {"index_bytes",fs::file_size(output)}, {"build_peak_rss_kib",usage.ru_maxrss}});
        return 0;
    } catch (const std::exception& error) {
        std::cerr << error.what() << std::endl;
        return 1;
    }
}
