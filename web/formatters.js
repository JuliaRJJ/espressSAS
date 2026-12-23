const names={
 CMC:'Критическая концентрация мицеллообразования (ККМ)',CMC_g_l:'ККМ по массе',
 AW_ST_CMC:'Поверхностное натяжение воздух–вода при ККМ',AW_ST_fixed_conc:'Поверхностное натяжение при заданной концентрации',
 IFT_oil_water:'Межфазное натяжение нефть–вода',IFT_min_oil_water:'Минимальное межфазное натяжение',
 Area_min:'Минимальная площадь на молекулу',Gamma_max:'Максимальный поверхностный избыток',
 Pi_CMC:'Поверхностное давление при ККМ',C20:'Концентрация для снижения натяжения на 20 мН/м',
 HLB:'Гидрофильно-липофильный баланс',HLD_Cc:'Характеристическая кривизна HLD',
 Active_matter_pct:'Содержание активного вещества',Cloud_point_c:'Температура помутнения',
 Biodegradation_pct:'Биоразлагаемость',Krafft_temp_c:'Температура Крафта',
 Emulsion_half_life_min:'Период полураспада эмульсии',Emulsion_gel_strength_Pa:'Прочность геля эмульсии',
 Emulsion_decay_rate_min_1:'Скорость распада эмульсии',Emulsion_yield_stress_Pa:'Предел текучести эмульсии',
 DST_gamma_eq:'Равновесное поверхностное натяжение',DST_gamma_final:'Конечное поверхностное натяжение',
 DST_relax_time:'Время релаксации',viscosity_mPa_s:'Вязкость',contact_angle_deg:'Краевой угол смачивания',
 Oil_recovery:'Нефтеотдача',Oil_recovery_incremental:'Прирост нефтеотдачи',Oil_recovery_waterflood:'Нефтеотдача при заводнении',
 Hydrolysis_k1_h_1:'Константа гидролиза первого порядка',Hydrolysis_k2_M_1_s_1:'Константа гидролиза второго порядка',
 IFT_dynamic_mN_m:'Динамическое межфазное натяжение',IFT_huh_mN_m:'Межфазное натяжение по Ху',
 Nc_capillary:'Капиллярное число',Pour_point_c:'Температура застывания',SP_opt_ml_ml:'Оптимальный параметр солюбилизации',
 S_opt_g_l:'Оптимальная солёность',Salt_tolerance_wt_pct:'Солеустойчивость',Sor_pct:'Остаточная нефтенасыщенность',
 Static_adsorption_mg_g:'Статическая адсорбция',amott_harvey_index:'Индекс Амотта–Харви',
 biodegradation_and_svhc_risk:'Биоразложение и риск SVHC',dynamic_retention_mg_g:'Динамическое удерживание',
 emulsified_water_pct:'Доля эмульгированной воды',salinity_tolerance_profile:'Профиль солеустойчивости',
 stability_profile:'Профиль стабильности',surfactant_retention_bio_pct:'Удерживание ПАВ',
 usbm_index:'Индекс USBM',water_compatibility_state:'Совместимость с водой',winsor_type:'Тип по Винзору'
};
Object.assign(names,{cmc:names.CMC,oil_water_ift:names.IFT_oil_water,air_water_tension_at_cmc:names.AW_ST_CMC});
export const prop=k=>names[k] || k;
export const medium=k=>({water:'вода',brine:'рассол',oil_water:'нефть–вода',oil_brine:'нефть–рассол',air_water:'воздух–вода'}[k]||k||'—');
export const kind=k=>({pure_surfactant:'Чистое ПАВ',commercial_surfactant:'Коммерческое ПАВ',formulation:'Рецептура',mixture:'Смесь',unresolved:'Тип не определён'}[k]||k||'Образец');
export const unit=k=>({'mol/L':'моль/л','mN/m':'мН/м','mol/m2':'моль/м²','nm2/molecule':'нм²/молекула',dimensionless:'безразм.',C:'°C'}[k]||k||'');
export const num=n=>n==null?'—':String(+Number(n).toPrecision(10)).replace('.',',');
export const title=r=>r.sample?.name || r.sample_name_reported || 'Образец без названия';
export const flag=v=>v==null?'не указано':v?'да':'нет';
