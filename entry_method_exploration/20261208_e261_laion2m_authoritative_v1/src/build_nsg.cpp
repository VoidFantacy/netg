#define main embedded_e206_main
#include "../../20261120_residual_budget_matched_table_v1/src/common.inc"
#undef main
#include <sys/resource.h>
using namespace e183;

int main(int argc, char** argv) {
    try {
        require(argc == 2, "build_nsg config.json");
        const auto c = read_json(argv[1]);
        const fs::path out = c.at("output");
        const fs::path partial = out.string() + ".partial";
        require(!fs::exists(out) && !fs::exists(partial), "fresh NSG destination");
        omp_set_dynamic(0);
        omp_set_num_threads(16);
        int actual = 0;
#pragma omp parallel
        {
#pragma omp single
            actual = omp_get_num_threads();
        }
        require(actual == 16, "actual 16 OpenMP threads");
        const auto start = Clock::now();
        const Matrix base(c.at("base"));
        require(base.format == "fbin" && base.n == 2000000 && base.d == 512 && base.start == 0,
                "E261 full raw base");
        const auto p = c.at("parameters");
        acsg::IndexACSGFlat index(base.d, p.at("R").get<int>(), faiss::METRIC_INNER_PRODUCT);
        index.nsg_L = p.at("L_build");
        index.nsg_C = p.at("C");
        index.acsg.alpha = p.at("alpha");
        index.acsg.beta = p.at("beta");
        index.acsg.rho = p.at("rho");
        index.acsg.lambda = p.at("lambda");
        index.acsg.iterations = p.at("iterations");
        index.acsg.thresholdrej = p.at("rejection");
        index.build_type = 1;
        index.verbose = true;
        auto t = Clock::now();
        index.add(base.n, base.row(0));
        const double construction = seconds(t);
        require(index.is_built && index.ntotal == base.n, "frozen full NSG graph");
        const auto* flat = dynamic_cast<const faiss::IndexFlat*>(index.storage);
        require(flat && std::memcmp(flat->get_xb(), base.row(0), base.n * base.d * 4) == 0,
                "NSG raw vectors match the full base");
        t = Clock::now();
        index.save(partial.c_str());
        require(fs::file_size(partial) > base.n * base.d * 4, "serialized base and adjacency");
        fs::rename(partial, out);
        rusage usage{};
        require(!getrusage(RUSAGE_SELF, &usage), "build RSS");
        fresh_json(out.string() + ".info", {{"dataset","laion2m"}, {"metric","ip"},
            {"normalization","none"}, {"parameters",p}, {"threads",actual},
            {"construction_time",construction}, {"save_seconds",seconds(t)},
            {"total_seconds",seconds(start)}, {"index_bytes",fs::file_size(out)},
            {"build_peak_rss_kib",usage.ru_maxrss}});
        return 0;
    } catch (const std::exception& error) {
        std::cerr << error.what() << std::endl;
        return 1;
    }
}
