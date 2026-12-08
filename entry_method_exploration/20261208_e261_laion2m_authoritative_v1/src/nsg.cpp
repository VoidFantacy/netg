#include "nsg_core.inc"

namespace {
using namespace e183;
using e258::Table;
using e258::Stages;

struct Routed {
    Router router;
    Posting hubs;
    e254::Pools scorer;

    Routed(const json& c, size_t d, size_t nbase)
        : router(c.at("router"), d, nbase),
          hubs(c.at("lookup"), nbase),
          scorer(fs::path(c.at("lookup")), nbase) {
        require(router.ids == hubs.labels, "router and posting label order");
    }
};

void build_router(const json& c) {
    const fs::path out = c.at("graph");
    require(!fs::exists(out), "fresh router output");
    const auto ids = read_raw<int32_t>(c.at("ids").get<std::string>());
    const auto w = read_raw<float>(c.at("W").get<std::string>());
    const bool gate = c.value("gate", false);
    const size_t d = c.at("d"), nbase = c.at("base_n");
    require(ids.size() == size_t(gate ? 512 : 815) && w.size() == ids.size()*d, "router shape");
    hnswlib::InnerProductSpace space(d);
    HNSW graph(&space, ids.size(), gate ? 256 : 16, gate ? 256 : 200, gate ? 100 : 20260828);
    for (size_t i = 0; i < ids.size(); ++i)
        graph.addPoint(w.data() + i*d, gate ? i : ids[i]);
    graph.setEf(10);
    const fs::path partial = out.string() + ".partial";
    graph.saveIndex(partial);
    fs::rename(partial, out);
    const Router checked(c,d,nbase);
    export_table(c.at("lookup"), ids, Rows(ids.size()), nbase, 32);
}

size_t resident_bytes() {
    std::ifstream fs("/proc/self/status");
    for (std::string line; std::getline(fs,line);)
        if (line.rfind("VmRSS:",0) == 0) return std::stoull(line.substr(6))*1024;
    throw std::runtime_error("missing VmRSS");
}

struct Job {
    std::string arm;
    int k, l;
    Routed* backend;
    const Table* table;
};

template<bool profile>
void run(const json& c) {
    check_threads(c);
    const fs::path root = c.at("output_dir");
    fs::create_directories(root);
    json binding;
    auto idx = load_index(c, binding);
    idx->acsg.set_flat_ip_batch4_enabled(true);
    const auto load_rss = resident_bytes();
    const auto queries = e258::queries_for(c);
    const size_t n = c.at("eval_n");
    require(queries.size() == n*idx->d, "frozen query shape");
    std::map<std::string,std::unique_ptr<Routed>> routes;
    for (const auto& item : c.at("routes").items())
        routes.emplace(item.key(), std::make_unique<Routed>(item.value(),idx->d,idx->ntotal));
    std::map<std::string,Table> tables;
    for (const auto& item : c.at("tables").items())
        tables.try_emplace(item.key(),item.value(),routes.at(item.value().at("route"))->hubs,idx->ntotal);
    const Method nsg{"NSG", "NSG", "", "", nullptr, nullptr};
    const auto rounds = c.value("rounds",2);
    require(rounds == 1 || rounds == 2, "frozen repeat count");
    size_t points = 0;
    auto peak_resident = resident_bytes();
    for (const auto& group : c.at("schedule")) {
        const int k = group.front().at("K");
        const fs::path out = root/group.front().at("group").get<std::string>();
        points += group.size();
        if (fs::exists(out/"complete.json")) continue;
        fs::path work = out.string()+".work";
        while (fs::exists(work)) work += ".retry";
        fresh_dir(work);
        std::vector<Job> jobs;
        for (const auto& row : group) {
            const std::string arm = row.at("arm"), route = row.at("route");
            const int l = row.at("L");
            require((k == 1 || k == 100) && row.at("K") == k && l >= k, "actual K and L");
            jobs.push_back({arm,k,l,route.empty() ? nullptr : routes.at(route).get(),
                            tables.count(arm) ? &tables.at(arm) : nullptr});
        }
        Batch warm(std::min(n,size_t(256)),k), destination(n,k);
        std::vector<std::unique_ptr<Batch>> first(jobs.size());
        std::vector<Stages> stages(profile ? n : 0);
        auto execute = [&](auto trace, const Job& job, Batch& pack) {
            if (job.backend)
                e258::batch<decltype(trace)::value,false>(*idx,job.backend->router,job.backend->hubs,
                    &job.backend->scorer,queries,pack,job.l,job.table,stages);
            else
                run_batch(*idx,queries,job.l,nsg,pack);
        };
        for (int rep = 0; rep < rounds; ++rep) {
            for (size_t i = 0; i < jobs.size(); ++i) {
                const size_t pos = rep ? jobs.size()-1-i : i;
                const auto& job = jobs[pos];
                check_threads(c);
                execute(std::false_type{}, job, warm);
                const auto start = Clock::now();
                {
                    Batch source(n,k);
                    execute(std::bool_constant<profile>{}, job, source);
                    copy_packet(source,destination);
                    asm volatile("" :: "g"(destination.ids.data()), "g"(source.ids.data()) : "memory");
                }
                const auto wall = seconds(start);
                check_threads(c);
                validate(destination,idx->ntotal);
                const auto path = work/(job.arm+"_L"+std::to_string(job.l));
                const auto checksum = packet_sha(destination);
                if (rep == 0) {
                    first[pos] = std::make_unique<Batch>(destination);
                    destination.save(path/"raw", false);
                } else {
                    all_same(destination,*first[pos]);
                }
                if constexpr (profile) write_raw(path/("stages"+std::to_string(rep)+".f64"),stages);
                const auto resident = resident_bytes();
                peak_resident = std::max(resident,peak_resident);
                const json log{{"K",k},{"param",job.l},{"L",job.l},{"method",job.arm},{"n",n},{"rep",rep},
                    {"seconds",wall},{"qps",n/wall},{"order",i},{"cpu",sched_getcpu()},
                    {"threads",process_threads()},{"sha256",checksum},{"resident_bytes",resident}};
                fresh_json(path/("round"+std::to_string(rep)+".json"),log);
                std::cout << log.dump() << std::endl;
            }
        }
        fresh_json(work/"complete.json",{{"points",jobs.size()},{"batches",rounds*jobs.size()}});
        fs::rename(work,out);
    }
    rusage usage{};
    require(!getrusage(RUSAGE_SELF,&usage),"peak RSS");
    fresh_json(root/"complete.json",{{"status","PASS_E261_NSG"},{"points",points},{"batches",points*rounds},
        {"binding",binding},{"index_load_rss_bytes",load_rss},{"query_resident_bytes",peak_resident},
        {"peak_rss_kib",usage.ru_maxrss},{"instrumented",profile},{"public_GT_read",false}});
}
}

int main(int argc, char** argv) {
    try {
        require(argc == 3,"nsg router|normal|profile CONFIG");
        const auto c = read_json(argv[2]);
        require(!c.contains("test_gt") && !c.contains("train_gt"),"no labels in query process");
        const std::string mode = argv[1];
        if (mode == "router") build_router(c);
        else if (mode == "normal") run<false>(c);
        else if (mode == "profile") run<true>(c);
        else throw std::runtime_error("unknown mode");
        return 0;
    } catch (const std::exception& e) {
        std::cerr << e.what() << std::endl;
        return 1;
    }
}
