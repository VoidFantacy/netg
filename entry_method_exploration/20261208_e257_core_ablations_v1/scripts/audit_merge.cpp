#include "../../20261207_e255_paper_main_baselines_v1/src/e254_frozen.inc"
#include <faiss/utils/distances.h>
#include <unordered_set>

namespace {
using namespace e183;

// Verify the final packets against an independent scalar full sort of
// the saved main results and the ordered, deduplicated posting candidates.
void audit(const json& config) {
    check_threads(config);
    const Matrix base(config.at("base"));
    const auto queries = e254::select_queries(config);
    const size_t n = config.at("eval_n");
    const Posting original(config.at("table"),base.n);
    const auto gate_hubs = read_raw<int32_t>(config.at("gate_router").at("ids").get<std::string>());
    const fs::path root = config.at("output_dir");
    uint64_t verified = 0;
    json checks = json::array();
    for (const auto& [arm,folder] : config.at("banks").items()) {
        const bool gate = arm.rfind("GATE",0)==0;
        const auto& labels = gate ? gate_hubs : original.labels;
        const auto cap = arm=="GATE+Greedy32" ? 32 : 64;
        const fs::path postings = folder;
        const auto stem = "B"+std::to_string(cap);
        const auto ids = read_raw<int32_t>(postings/(stem+".ids.i32"));
        const auto counts = read_raw<uint8_t>(postings/(stem+".counts.i8"));
        std::map<int32_t,size_t> slots;
        for (size_t i=0; i<labels.size(); ++i) slots.emplace(labels[i],i);
        require(counts.size()==labels.size() && ids.size()==labels.size()*cap,"oracle table dimensions");

        for (int k : {1,100}) {
            const auto point = root/("K"+std::to_string(k)+"_P200");
            const auto main = point/(gate ? "GATE" : "GT10")/"raw";
            const auto final = point/arm/"raw";
            const auto routes = read_raw<int32_t>(main/"entry_ids.i32");
            const auto before = read_raw<int32_t>(main/"ids.i32");
            const auto before_distances = read_raw<float>(main/"distances.f32");
            const auto after = read_raw<int32_t>(final/"ids.i32");
            const auto after_distances = read_raw<float>(final/"distances.f32");
            require(routes.size()==3*n && before.size()==n*k && after.size()==n*k &&
                    before_distances.size()==n*k && after_distances.size()==n*k, "oracle packet dimensions");

            struct Entry { float distance; int32_t id; };
            std::unordered_set<int32_t> seen;
            std::vector<Entry> pool;
            pool.reserve(k+3*cap);
            uint64_t candidates = 0;
            for (size_t i=0; i<n; ++i) {
                seen.clear();
                pool.clear();
                for (int j=0; j<k; ++j) {
                    const auto id = before[i*k+j];
                    seen.insert(id);
                    pool.push_back({before_distances[i*k+j],id});
                }
                const float* q = queries.data()+i*base.d;
                for (int j=0; j<3; ++j) {
                    const auto slot = slots.at(routes[3*i+j]);
                    for (int position=0; position<counts[slot]; ++position) {
                        const auto id = ids[slot*cap+position];
                        if (!seen.insert(id).second) continue;
                        const float distance = -faiss::fvec_inner_product(q,base.row(id),base.d);
                        pool.push_back({distance,id});
                        ++candidates;
                    }
                }
                std::stable_sort(pool.begin(),pool.end(),[](const Entry& a,const Entry& b) {
                    return a.distance < b.distance;
                });
                for (int j=0; j<k; ++j)
                    if (pool[j].id!=after[i*k+j] || !equal_float(pool[j].distance,after_distances[i*k+j]))
                        throw std::runtime_error(arm+" full-sort mismatch at K="+std::to_string(k)+
                            " row="+std::to_string(i)+" rank="+std::to_string(j));
            }
            verified += n;
            checks.push_back({{"method",arm},{"K",k},{"L",200},{"n",n},{"candidates",candidates}});
        }
    }
    std::cout << json({{"status","PASS_E257_SCALAR_MERGE"},{"verified_queries",verified},
                       {"used_GT",false},{"checks",checks}}).dump(2) << std::endl;
}
}

int main(int argc,char** argv) {
    try {
        e183::require(argc==2,"audit_merge config.json");
        audit(e183::read_json(argv[1]));
        return 0;
    } catch (const std::exception& e) {
        std::cerr << e.what() << std::endl;
        return 1;
    }
}
